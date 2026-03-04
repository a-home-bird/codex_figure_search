import argparse
import hashlib
import sqlite3
from pathlib import Path
from typing import Iterable, List, Optional

import feedparser
import fitz  # PyMuPDF
import requests

ARXIV_API = "http://export.arxiv.org/api/query"


def init_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS papers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL,
            source_id TEXT NOT NULL,
            title TEXT NOT NULL,
            abstract TEXT,
            venue TEXT,
            year INTEGER,
            pdf_path TEXT,
            UNIQUE(source, source_id)
        );

        CREATE TABLE IF NOT EXISTS figures (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            paper_id INTEGER NOT NULL,
            page INTEGER NOT NULL,
            image_path TEXT NOT NULL,
            caption TEXT,
            image_hash TEXT,
            FOREIGN KEY(paper_id) REFERENCES papers(id),
            UNIQUE(paper_id, page, image_hash)
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS figure_fts USING fts5(
            title,
            abstract,
            caption,
            content=''
        );
        """
    )
    conn.commit()
    conn.close()


def load_venues(path: Optional[Path]) -> List[str]:
    if not path:
        return []
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip().lower()
        if not line or line.startswith("#"):
            continue
        items.append(line)
    return items


def venue_match(title: str, summary: str, venues: List[str]) -> bool:
    if not venues:
        return True
    text = f"{title} {summary}".lower()
    return any(v in text for v in venues)


def fetch_arxiv(query: str, max_results: int = 50) -> Iterable[dict]:
    params = {
        "search_query": query,
        "start": 0,
        "max_results": max_results,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    r = requests.get(ARXIV_API, params=params, timeout=30)
    r.raise_for_status()
    feed = feedparser.parse(r.text)
    for e in feed.entries:
        pdf_link = None
        for l in e.links:
            if getattr(l, "type", "") == "application/pdf":
                pdf_link = l.href
                break
        yield {
            "source": "arxiv",
            "source_id": e.id.split("/abs/")[-1],
            "title": e.title.replace("\n", " ").strip(),
            "abstract": e.summary.replace("\n", " ").strip(),
            "year": int(e.published[:4]),
            "pdf_url": pdf_link,
        }


def download_pdf(url: str, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    out_path.write_bytes(resp.content)


def extract_figures(pdf_path: Path, image_dir: Path):
    image_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(pdf_path)
    figures = []
    for page_idx in range(len(doc)):
        page = doc[page_idx]
        text_blocks = page.get_text("blocks")
        images = page.get_images(full=True)
        for img_idx, img in enumerate(images):
            xref = img[0]
            base = doc.extract_image(xref)
            img_bytes = base["image"]
            ext = base.get("ext", "png")
            h = hashlib.sha1(img_bytes).hexdigest()
            img_name = f"{pdf_path.stem}_p{page_idx+1}_{img_idx}.{ext}"
            img_path = image_dir / img_name
            img_path.write_bytes(img_bytes)

            caption = find_caption(text_blocks)
            figures.append(
                {
                    "page": page_idx + 1,
                    "image_path": str(img_path),
                    "caption": caption,
                    "image_hash": h,
                }
            )
    doc.close()
    return figures


def find_caption(text_blocks) -> str:
    candidates = []
    for b in text_blocks:
        txt = (b[4] or "").strip()
        low = txt.lower()
        if low.startswith("figure") or low.startswith("fig."):
            candidates.append(txt)
    return candidates[0] if candidates else ""


def upsert_paper(conn: sqlite3.Connection, paper: dict, pdf_path: Path) -> int:
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO papers(source, source_id, title, abstract, venue, year, pdf_path)
        VALUES(?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source, source_id) DO UPDATE SET
            title=excluded.title,
            abstract=excluded.abstract,
            year=excluded.year,
            pdf_path=excluded.pdf_path
        """,
        (
            paper["source"],
            paper["source_id"],
            paper["title"],
            paper["abstract"],
            paper.get("venue"),
            paper.get("year"),
            str(pdf_path),
        ),
    )
    conn.commit()
    cur.execute(
        "SELECT id FROM papers WHERE source=? AND source_id=?",
        (paper["source"], paper["source_id"]),
    )
    return cur.fetchone()[0]


def insert_figures(conn: sqlite3.Connection, paper_id: int, paper: dict, figures: List[dict]) -> None:
    cur = conn.cursor()
    for fig in figures:
        cur.execute(
            """
            SELECT id FROM figures
            WHERE paper_id=? AND page=? AND image_hash=?
            """,
            (paper_id, fig["page"], fig["image_hash"]),
        )
        row = cur.fetchone()
        if row:
            continue

        cur.execute(
            """
            INSERT INTO figures(paper_id, page, image_path, caption, image_hash)
            VALUES(?, ?, ?, ?, ?)
            """,
            (paper_id, fig["page"], fig["image_path"], fig["caption"], fig["image_hash"]),
        )
        figure_id = cur.lastrowid
        cur.execute(
            """
            INSERT INTO figure_fts(rowid, title, abstract, caption)
            VALUES(?, ?, ?, ?)
            """,
            (figure_id, paper["title"], paper["abstract"], fig["caption"]),
        )
    conn.commit()


def cmd_ingest_arxiv(args: argparse.Namespace) -> None:
    venues = load_venues(Path(args.venues) if args.venues else None)
    db_path = Path(args.db)
    conn = sqlite3.connect(db_path)

    for paper in fetch_arxiv(args.query, args.max_results):
        if not paper["pdf_url"]:
            continue
        if not venue_match(paper["title"], paper["abstract"], venues):
            continue

        pdf_path = Path(args.pdf_dir) / f"{paper['source_id'].replace('/', '_')}.pdf"
        if not pdf_path.exists():
            download_pdf(paper["pdf_url"], pdf_path)

        paper_id = upsert_paper(conn, paper, pdf_path)
        figures = extract_figures(pdf_path, Path(args.img_dir))
        insert_figures(conn, paper_id, paper, figures)

    conn.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Figure search ingest pipeline")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init-db")
    p_init.add_argument("--db", required=True)
    p_init.set_defaults(func=lambda a: init_db(Path(a.db)))

    p_arxiv = sub.add_parser("ingest-arxiv")
    p_arxiv.add_argument("--query", required=True)
    p_arxiv.add_argument("--max-results", type=int, default=20)
    p_arxiv.add_argument("--pdf-dir", required=True)
    p_arxiv.add_argument("--img-dir", required=True)
    p_arxiv.add_argument("--db", required=True)
    p_arxiv.add_argument("--venues")
    p_arxiv.set_defaults(func=cmd_ingest_arxiv)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
