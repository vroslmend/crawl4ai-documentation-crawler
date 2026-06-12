import asyncio
import os
from pathlib import Path
from test_markdown_extraction import SequentialDocumentationExtractor

# Add these import statements
from crawl4ai import CrawlerRunConfig, AsyncWebCrawler, CacheMode
from crawl4ai.content_scraping_strategy import LXMLWebScrapingStrategy

async def inspect_and_save_raw_html():
    start_url = "https://motion.dev/docs/react-animation"
    output_dir = "temp_raw_html_output"
    max_pages = 2

    Path(output_dir).mkdir(exist_ok=True)

    extractor = SequentialDocumentationExtractor(
        base_url=start_url,
        output_dir=output_dir
    )

    pages_to_save = []
    current_url = start_url
    visited_urls = set()

    async with AsyncWebCrawler() as crawler: # AsyncWebCrawler used here
        while current_url and len(pages_to_save) < max_pages:
            if current_url in visited_urls:
                print(f"Skipping already visited: {current_url}")
                break

            print(f"📄 Fetching raw HTML for: {current_url}")

            try:
                config = CrawlerRunConfig( # CrawlerRunConfig used here
                    scraping_strategy=LXMLWebScrapingStrategy(), # LXMLWebScrapingStrategy used here
                    cache_mode=CacheMode.BYPASS, # CacheMode used here
                    verbose=False,
                )

                result = await crawler.arun(url=current_url, config=config)

                if not result or not result[0].html:
                    print(f"❌ Failed to get raw content from: {current_url}")
                    break

                raw_html_content = result[0].html
                visited_urls.add(current_url)

                title = extractor.extract_doc_title(raw_html_content, current_url)
                nav_links = extractor.extract_navigation_links(raw_html_content, current_url)

                pages_to_save.append({
                    'url': current_url,
                    'title': title,
                    'raw_html': raw_html_content,
                    'nav_links': nav_links
                })
                print(f"✅ Fetched raw HTML for: {title}")

                next_url = nav_links.get('next')
                if next_url and next_url not in visited_urls:
                    current_url = next_url
                else:
                    print("📍 No more unique pages to fetch (reached end or circular reference)")
                    break

                await asyncio.sleep(0.5)
            except Exception as e:
                print(f"❌ Error fetching {current_url}: {str(e)}")
                break

    if pages_to_save:
        print(f"\n💾 Saving {len(pages_to_save)} raw HTML files to '{output_dir}'...")
        for i, page_data in enumerate(pages_to_save, 1):
            filename = f"{i:03d}_{Path(page_data['url']).name.replace('.', '_')}.html"
            filepath = Path(output_dir) / filename

            try:
                with open(filepath, 'w', encoding='utf-8') as f:
                    f.write(page_data['raw_html'])
                print(f"✅ Saved raw HTML: {filename}")
            except Exception as e:
                print(f"❌ Error saving raw HTML for {page_data['url']}: {str(e)}")
    else:
        print("No raw HTML pages were fetched.")

if __name__ == "__main__":
    asyncio.run(inspect_and_save_raw_html())