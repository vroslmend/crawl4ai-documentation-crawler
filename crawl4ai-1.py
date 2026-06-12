import asyncio
import os
from pathlib import Path
from urllib.parse import urlparse, urljoin
import re
from datetime import datetime

from crawl4ai import AsyncWebCrawler, CrawlerRunConfig, CacheMode
from crawl4ai.markdown_generation_strategy import DefaultMarkdownGenerator
from crawl4ai.deep_crawling import BFSDeepCrawlStrategy
from crawl4ai.deep_crawling.filters import (
    FilterChain,
    DomainFilter,
    URLPatternFilter,
    ContentTypeFilter
)


class DocumentationToMarkdownExtractor:
    """
    Extracts content from documentation websites and converts to markdown format.
    """
    
    def __init__(self, base_url: str, output_dir: str = "extracted_docs"):
        self.base_url = base_url
        self.output_dir = Path(output_dir)
        self.domain = urlparse(base_url).netloc
        self.processed_urls = set()
        
        # Create output directory
        self.output_dir.mkdir(exist_ok=True)
        
    def setup_crawler_config(self, 
                           max_depth: int = 2,
                           max_pages: int = 50,
                           url_patterns: list = None):
        """
        Configure the crawler for documentation extraction.
        """
        # Create filter chain
        filter_chain = FilterChain([
            # Stay within the same domain
            DomainFilter(allowed_domains=[self.domain]),
            
            # Focus on documentation-related URLs
            URLPatternFilter(patterns=url_patterns),
            
            # Only HTML content
            ContentTypeFilter(allowed_types=["text/html"])
        ])
        
        # Configure crawler
        config = CrawlerRunConfig(
            deep_crawl_strategy=BFSDeepCrawlStrategy(
                max_depth=max_depth,
                include_external=False,
                filter_chain=filter_chain,
                max_pages=max_pages
            ),
            markdown_generator=DefaultMarkdownGenerator(
                options={
                    "escape_html": False,
                }
            ),
            stream=True,
            verbose=True,
            # Additional options for better content extraction
            word_count_threshold=10,
            cache_mode=CacheMode.BYPASS,
            page_timeout=30000,
            wait_until="domcontentloaded"
        )
        
        return config
    
    def extract_title_from_content(self, content: str) -> str:
        """
        Extract title from markdown content.
        """
        # Look for first H1 header
        h1_match = re.search(r'^# (.+)$', content, re.MULTILINE)
        if h1_match:
            return h1_match.group(1).strip()
        
        # Look for first H2 header if no H1
        h2_match = re.search(r'^## (.+)$', content, re.MULTILINE)
        if h2_match:
            return h2_match.group(1).strip()
        
        return None
    
    def generate_filename(self, url: str, title: str = None) -> str:
        """
        Generate a clean filename for the markdown file.
        """
        parsed_url = urlparse(url)
        
        if title:
            # Use title if available
            filename = re.sub(r'[^\w\s-]', '', title.lower())
            filename = re.sub(r'[-\s]+', '-', filename)
        else:
            # Use URL path
            path_parts = [p for p in parsed_url.path.split('/') if p]
            filename = '-'.join(path_parts) if path_parts else 'index'
            filename = re.sub(r'[^\w-]', '', filename)
        
        return f"{filename}.md"
    
    async def extract_documentation(self, 
                                  max_depth: int = 2,
                                  max_pages: int = 50,
                                  url_patterns: list = None):
        """
        Main method to extract documentation content.
        """
        print(f"🚀 Starting documentation extraction from: {self.base_url}")
        print(f"📁 Output directory: {self.output_dir}")
        
        config = self.setup_crawler_config(max_depth, max_pages, url_patterns)
        
        results = []
        processed_files = []
        
        self.processed_urls = set()
        
        async with AsyncWebCrawler() as crawler:
            try:
                async for result in await crawler.arun(self.base_url, config=config):
                    normalized_url = result.url.rstrip('/')
                    if normalized_url in self.processed_urls:
                        print(f"🔗 Skipping duplicate URL: {result.url}")
                        continue
                    self.processed_urls.add(normalized_url)
                    
                    if result.success and result.markdown:
                        markdown_content = result.markdown
                        
                        # Extract title for filename and validation
                        title = self.extract_title_from_content(markdown_content)
                        
                        # Check for and skip "Page not found" pages
                        if title and "page not found" in title.lower():
                            print(f"⚠️ Skipping 'Page not found': {result.url}")
                            continue

                        # Add metadata header
                        header = f"""---
title: {title or urlparse(result.url).path.split('/')[-1]}
url: {result.url}
extracted_at: {datetime.now().isoformat()}
---

"""
                        full_markdown_content = header + markdown_content
                        
                        results.append(result)
                        
                        filename = self.generate_filename(result.url, title)
                        
                        # Ensure unique filename
                        counter = 1
                        original_filename = filename
                        while (self.output_dir / filename).exists():
                            name, ext = original_filename.rsplit('.', 1)
                            filename = f"{name}-{counter}.{ext}"
                            counter += 1
                        
                        # Save to file
                        file_path = self.output_dir / filename
                        with open(file_path, 'w', encoding='utf-8') as f:
                            f.write(full_markdown_content)
                        
                        processed_files.append({
                            'url': result.url,
                            'file': filename,
                            'title': title,
                            'depth': result.metadata.get('depth', 0),
                            'score': result.metadata.get('score', 0)
                        })
                        
                        print(f"✅ Extracted: {result.url} -> {filename}")
                        print(f"   Score: {result.metadata.get('score', 0):.2f} | "
                              f"Depth: {result.metadata.get('depth', 0)}")
                        
            except Exception as e:
                print(f"❌ Error during crawling: {e}")
                return []
        
        # Generate index file
        await self.generate_index_file(processed_files)
        
        print(f"\n🎉 Extraction complete!")
        print(f"📊 Total pages extracted: {len(processed_files)}")
        print(f"📁 Files saved to: {self.output_dir}")
        
        return processed_files
    
    async def generate_index_file(self, processed_files: list):
        """
        Generate an index markdown file with links to all extracted content.
        """
        index_content = f"""# Documentation Index

Extracted from: [{self.base_url}]({self.base_url})
Generated at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

## Extracted Pages ({len(processed_files)} total)

"""
        
        # Group by depth
        depth_groups = {}
        for file_info in processed_files:
            depth = file_info['depth']
            if depth not in depth_groups:
                depth_groups[depth] = []
            depth_groups[depth].append(file_info)
        
        for depth in sorted(depth_groups.keys()):
            index_content += f"\n### Depth {depth}\n\n"
            
            # Sort by score (highest first)
            files_at_depth = sorted(depth_groups[depth], 
                                  key=lambda x: x['score'], 
                                  reverse=True)
            
            for file_info in files_at_depth:
                title = file_info['title'] or file_info['file'].replace('.md', '')
                score = file_info['score']
                index_content += f"- [{title}](./{file_info['file']}) (Score: {score:.2f})\n"
                index_content += f"  - URL: {file_info['url']}\n"
        
        # Save index file
        index_path = self.output_dir / "README.md"
        with open(index_path, 'w', encoding='utf-8') as f:
            f.write(index_content)
        
        print(f"📋 Index file created: {index_path}")


# Example usage and main function
async def main():
    """
    Extract Framer Motion / Motion documentation
    """
    
    # Configuration for Motion.dev documentation
    DOCUMENTATION_URL = "https://motion.dev/"
    OUTPUT_DIR = "motion_docs"
    MAX_DEPTH = 3  # Motion docs have good hierarchical structure
    MAX_PAGES = 100  # Motion has comprehensive docs, allow more pages
    
    # URL patterns specific to Motion documentation structure
    URL_PATTERNS = [
        "!https://motion.dev/docs/*/*",
        "https://motion.dev/docs/*",
        "!*motion.dev/about*",
        "!*motion.dev/blog*",
        "!*motion.dev/plus*",
        "!*motion.dev/updates*",
        "!*motion.dev/sponsor*",
        "!*examples.motion.dev*"
    ]
    
    # Create extractor
    extractor = DocumentationToMarkdownExtractor(
        base_url=DOCUMENTATION_URL,
        output_dir=OUTPUT_DIR
    )
    
    try:
        # Extract documentation
        results = await extractor.extract_documentation(
            max_depth=MAX_DEPTH,
            max_pages=MAX_PAGES,
            url_patterns=URL_PATTERNS
        )
        
        if results:
            print("\n" + "="*50)
            print("EXTRACTION SUMMARY")
            print("="*50)
            
            # Print statistics
            total_pages = len(results)
            avg_score = sum(r['score'] for r in results) / total_pages if total_pages > 0 else 0
            
            print(f"Total pages extracted: {total_pages}")
            print(f"Average relevance score: {avg_score:.3f}")
            print(f"Output directory: {OUTPUT_DIR}")
            
            # Show top 5 pages by score
            top_pages = sorted(results, key=lambda x: x['score'], reverse=True)[:5]
            print(f"\nTop 5 Motion documentation pages by relevance:")
            for i, page in enumerate(top_pages, 1):
                print(f"{i}. {page['title'] or 'Untitled'} (Score: {page['score']:.3f})")
                print(f"   File: {page['file']}")
            
            print(f"\n💡 Tip: Check the README.md file in '{OUTPUT_DIR}' for a complete index of all extracted pages!")
            print(f"🔗 Original docs: https://motion.dev/docs")
        
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()


# Quick setup function for common documentation sites
async def extract_motion_docs():
    """
    Quick function to extract Motion documentation with optimal settings.
    """
    extractor = DocumentationToMarkdownExtractor(
        base_url="https://motion.dev/",
        output_dir="motion_docs"
    )
    
    try:
        return await extractor.extract_documentation(
            url_patterns=[
                "!https://motion.dev/docs/*/*",
                "https://motion.dev/docs/*",
                "!*motion.dev/about*",
                "!*motion.dev/blog*",
                "!*motion.dev/plus*",
                "!*motion.dev/updates*",
                "!*motion.dev/sponsor*",
                "!*examples.motion.dev*"
            ]
        )
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    asyncio.run(main())