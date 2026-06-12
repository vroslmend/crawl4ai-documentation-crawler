import scrapy
from scrapy.http import Response
from scrapy_playwright.page import PageMethod
import html2text
from pathlib import Path
import re

class DocsSpider(scrapy.Spider):
    name = "docs"
    allowed_domains = ["motion.dev"]
    start_urls = ["https://motion.dev/docs/"]
    
    # Create a directory to store the markdown files
    output_dir = Path("motion_docs")
    output_dir.mkdir(exist_ok=True)

    def start_requests(self):
        for url in self.start_urls:
            yield scrapy.Request(
                url,
                meta=dict(
                    playwright=True,
                    playwright_page_methods=[
                        PageMethod("wait_for_selector", "main")
                    ],
                ),
                callback=self.parse,
            )

    def parse(self, response: Response):
        # Extract content from the main part of the page
        main_content_html = response.css("main").get()
        if not main_content_html:
            self.logger.warning(f"No <main> content found on {response.url}")
            return
            
        # Convert HTML to Markdown
        h = html2text.HTML2Text()
        h.ignore_links = False
        markdown_content = h.handle(main_content_html)
        
        # Get title for filename
        title = response.css("h1::text").get()
        if title:
            # Sanitize title for filename
            filename = re.sub(r'[^\w\s-]', '', title.lower()).strip()
            filename = re.sub(r'[-\s]+', '-', filename) + ".md"
        else:
            # Fallback to URL path for filename
            path_part = response.url.split("/")[-1] or "index"
            filename = f"{path_part}.md"

        # Save the markdown file
        file_path = self.output_dir / filename
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(f"# {title}\n\n")
            f.write(f"Source: {response.url}\n\n")
            f.write(markdown_content)
            
        self.logger.info(f"Saved content from {response.url} to {file_path}")

        # Find all links and follow the ones that match our pattern
        for link in response.css('a::attr(href)').getall():
            abs_url = response.urljoin(link)
            
            # Follow only links under /docs/ and only one level deep
            if re.match(r"^https://motion\.dev/docs/[^/]+/?$", abs_url):
                yield scrapy.Request(
                    abs_url,
                    meta=dict(
                        playwright=True,
                        playwright_page_methods=[
                            PageMethod("wait_for_selector", "main")
                        ],
                    ),
                    callback=self.parse,
                )
