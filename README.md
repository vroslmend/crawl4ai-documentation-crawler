# Documentation Crawler

A Python tool that crawls a library's documentation site and converts every page into clean markdown files. I built it so I could feed current, complete docs to AI assistants as context, and read them offline.

Built on [Crawl4AI](https://github.com/unclecode/crawl4ai)'s async crawler.

## What it does

- BFS deep-crawls a docs site from a base URL, staying on-domain
- Filters URLs by pattern (include/exclude globs) and content type, so it only touches actual documentation pages
- Converts each page to markdown with a frontmatter header (title, source URL, extraction date)
- Scores pages by relevance, skips duplicates and "page not found" pages
- Writes everything to an output folder with an auto-generated index

## Usage

```bash
pip install -r requirements.txt
python crawl4ai-1.py
```

The `extract_motion_docs()` function shows the intended setup — point `DocumentationToMarkdownExtractor` at a base URL, give it URL patterns to include/exclude, and it handles the rest:

```python
extractor = DocumentationToMarkdownExtractor(
    base_url="https://motion.dev/",
    output_dir="motion_docs",
)
await extractor.extract_documentation(
    url_patterns=[
        "https://motion.dev/docs/*",
        "!*motion.dev/blog*",
    ]
)
```

## Notes

`motion_crawler/` is an earlier attempt at the same idea using Scrapy, kept for reference. The Crawl4AI version replaced it — handling JavaScript-rendered docs sites properly needed a real browser underneath.
