import argparse
import sqlite3


def search(db: str, query: str, limit: int = 20):
    conn = sqlite3.connect(db)
    cur = conn.cursor()
    cur.execute(
        """
        SELECT p.title, p.source, p.source_id, f.page, f.image_path, f.caption
        FROM figure_fts ft
        JOIN figures f ON f.id = ft.rowid
        JOIN papers p ON p.id = f.paper_id
        WHERE figure_fts MATCH ?
        LIMIT ?
        """,
        (query, limit),
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def main():
    parser = argparse.ArgumentParser(description="Search figures")
    parser.add_argument("--db", required=True)
    parser.add_argument("--query", required=True)
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()

    rows = search(args.db, args.query, args.limit)
    for r in rows:
        print(f"title={r[0]} | source={r[1]}:{r[2]} | page={r[3]} | image={r[4]}\ncaption={r[5]}\n")


if __name__ == "__main__":
    main()
