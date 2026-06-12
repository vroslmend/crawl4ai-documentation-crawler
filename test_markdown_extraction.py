#!/usr/bin/env python3
"""
Modern Documentation Web Crawler using Crawl4AI
A powerful async web crawler for extracting documentation into markdown using AI-powered content extraction.

Dependencies:
pip install crawl4ai beautifulsoup4 aiofiles click pyyaml markdownify asyncio-throttle
"""

import asyncio
import aiofiles
import json
import re
from pathlib import Path
from urllib.parse import urljoin, urlparse
from dataclasses import dataclass, field
from typing import Set, List, Dict, Optional, Tuple, Any
import logging
from datetime import datetime
import click
import yaml
import hashlib
from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig
from crawl4ai.extraction_strategy import LLMExtractionStrategy, CosineStrategy
from crawl4ai.chunking_strategy import RegexChunking
from crawl4ai.cache_context import CacheMode
import markdownify

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@dataclass
class DocCrawlerConfig:
    """Configuration for the documentation crawler."""
    base_url: str
    output_dir: Path = Path('./extracted_docs')
    max_depth: int = 3
    max_pages: int = 100
    delay: float = 1.0
    browser_type: str = "chromium"  # chromium, firefox, webkit
    headless: bool = True
    user_agent: str = "Crawl4AI-DocExtractor/1.0"
    
    # Content extraction settings
    extract_strategy: str = "cosine"  # llm, cosine, or basic
    semantic_filter: str = "documentation, tutorial, guide, API reference, manual"
    
    # URL filtering
    follow_patterns: List[str] = field(default_factory=lambda: [
        r'/docs?/', r'/documentation/', r'/guide/', r'/tutorial/', 
        r'/api/', r'/reference/', r'/manual/', r'/help/', r'/wiki/'
    ])
    ignore_patterns: List[str] = field(default_factory=lambda: [
        r'\.(pdf|zip|tar|gz|exe|dmg|jpg|png|gif|svg|ico)$',
        r'/download/', r'/login/', r'/register/', r'/signup/',
        r'#(?!.*(?:example|usage|tutorial))', r'mailto:', r'tel:',
        r'/blog/', r'/news/', r'/press/', r'/about/'
    ])
    
    # Content selectors for fallback
    content_selectors: List[str] = field(default_factory=lambda: [
        'main', 'article', '.content', '.documentation', '.docs', 
        '.doc-content', '[role="main"]', '.main-content', '#content'
    ])

class DocumentationExtractor:
    """Advanced documentation crawler using Crawl4AI for intelligent content extraction."""
    
    def __init__(self, config: DocCrawlerConfig):
        self.config = config
        self.visited: Set[str] = set()
        self.failed: Set[str] = set()
        self.extracted_docs: Dict[str, Dict[str, Any]] = {}
        self.crawler: Optional[AsyncWebCrawler] = None
        
        # Create output directory
        self.config.output_dir.mkdir(parents=True, exist_ok=True)
        
        # Setup browser config
        self.browser_config = BrowserConfig(
            browser_type=self.config.browser_type,
            headless=self.config.headless,
            user_agent=self.config.user_agent,
            verbose=True
        )
        
        # Setup extraction strategy
        self.extraction_strategy = self._create_extraction_strategy()
        
    def _create_extraction_strategy(self):
        """Create the appropriate extraction strategy based on config."""
        if self.config.extract_strategy == "llm":
            return LLMExtractionStrategy(
                provider="ollama/llama3.2",  # You can change this to your preferred model
                api_token=None,
                instruction="""
                Extract the main documentation content from this page. Focus on:
                1. Technical documentation, tutorials, and guides
                2. Code examples and API references  
                3. Installation and setup instructions
                4. Configuration and usage examples
                
                Ignore navigation, advertisements, and boilerplate content.
                Preserve the structure and formatting of the documentation.
                """
            )
        elif self.config.extract_strategy == "cosine":
            return CosineStrategy(
                semantic_filter=self.config.semantic_filter,
                word_count_threshold=100,
                max_dist=0.2,
                top_k=3
            )
        else:
            return None  # Use basic extraction
    
    def _should_follow_url(self, url: str, base_url: str) -> bool:
        """Determine if URL should be crawled based on patterns."""
        # Must be same domain or subdomain
        base_domain = urlparse(base_url).netloc
        url_domain = urlparse(url).netloc
        
        if not (url_domain == base_domain or url_domain.endswith(f'.{base_domain}')):
            return False
        
        # Check ignore patterns
        for pattern in self.config.ignore_patterns:
            if re.search(pattern, url, re.IGNORECASE):
                return False
        
        # Check follow patterns
        for pattern in self.config.follow_patterns:
            if re.search(pattern, url, re.IGNORECASE):
                return True
        
        return False
    
    def _extract_links(self, html_content: str, current_url: str) -> List[str]:
        """Extract relevant links from HTML content."""
        from bs4 import BeautifulSoup
        
        soup = BeautifulSoup(html_content, 'html.parser')
        links = []
        
        for link in soup.find_all('a', href=True):
            href = link['href']
            full_url = urljoin(current_url, href)
            
            if self._should_follow_url(full_url, self.config.base_url):
                links.append(full_url)
        
        return list(set(links))  # Remove duplicates
    
    def _clean_filename(self, url: str) -> str:
        """Create a clean filename from URL."""
        parsed = urlparse(url)
        path = parsed.path.strip('/')
        
        if not path or path == '':
            return 'index'
        
        # Replace special characters
        filename = re.sub(r'[^\w\-_./]', '_', path)
        filename = re.sub(r'_+', '_', filename)
        filename = filename.replace('/', '_')
        
        return filename[:100]  # Limit length
    
    def _convert_to_markdown(self, html_content: str, title: str = "") -> str:
        """Convert HTML content to clean markdown."""
        # Remove unwanted elements
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html_content, 'html.parser')
        
        # Remove script, style, nav, footer, etc.
        for tag in soup(['script', 'style', 'nav', 'footer', 'header', 'aside']):
            tag.decompose()
        
        # Convert to markdown
        markdown = markdownify.markdownify(
            str(soup), 
            heading_style='ATX',
            bullets='-',
            strip=['script', 'style']
        )
        
        # Clean up markdown
        markdown = re.sub(r'\n\s*\n\s*\n', '\n\n', markdown)  # Remove excessive newlines
        markdown = markdown.strip()
        
        # Add title if provided
        if title:
            markdown = f"# {title}\n\n{markdown}"
        
        return markdown
    
    async def crawl_page(self, url: str) -> Optional[Dict[str, Any]]:
        """Crawl a single page and extract documentation content."""
        if url in self.visited or url in self.failed:
            return None
        
        self.visited.add(url)
        logger.info(f"Crawling: {url}")
        
        try:
            # Configure crawler run
            config = CrawlerRunConfig(
                cache_mode=CacheMode.BYPASS,
                extraction_strategy=self.extraction_strategy,
                chunking_strategy=RegexChunking(),
                css_selector=' '.join(self.config.content_selectors),
                word_count_threshold=50,
                remove_overlay_elements=True,
                simulate_user=True,
                override_navigator=True
            )
            
            # Crawl the page
            result = await self.crawler.arun(url=url, config=config)
            
            if not result.success:
                logger.error(f"Failed to crawl {url}: {result.status_code}")
                self.failed.add(url)
                return None
            
            # Extract content
            if result.extracted_content:
                # Use AI-extracted content
                content = result.extracted_content
                if isinstance(content, list) and content:
                    content = '\n\n'.join([item.get('content', '') for item in content])
                elif isinstance(content, dict):
                    content = content.get('content', str(content))
                else:
                    content = str(content)
            else:
                # Fallback to markdown conversion
                content = self._convert_to_markdown(result.cleaned_html, result.title)
            
            # Extract links for further crawling
            links = self._extract_links(result.html, url)
            
            doc_data = {
                'url': url,
                'title': result.title or self._clean_filename(url),
                'content': content,
                'links': links,
                'word_count': len(content.split()) if content else 0,
                'crawled_at': datetime.now().isoformat(),
                'status_code': result.status_code
            }
            
            logger.info(f"Extracted {doc_data['word_count']} words from {url}")
            return doc_data
            
        except Exception as e:
            logger.error(f"Error crawling {url}: {str(e)}")
            self.failed.add(url)
            return None
    
    async def save_document(self, doc_data: Dict[str, Any]) -> None:
        """Save extracted document to markdown file."""
        filename = self._clean_filename(doc_data['url'])
        file_path = self.config.output_dir / f"{filename}.md"
        
        # Ensure directory exists
        file_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Prepare content with metadata
        metadata = f"""---
title: {doc_data['title']}
url: {doc_data['url']}
word_count: {doc_data['word_count']}
crawled_at: {doc_data['crawled_at']}
---

"""
        
        full_content = metadata + doc_data['content']
        
        async with aiofiles.open(file_path, 'w', encoding='utf-8') as f:
            await f.write(full_content)
        
        logger.info(f"Saved: {file_path}")
    
    async def crawl_documentation(self) -> Dict[str, Any]:
        """Main crawling method with breadth-first traversal."""
        async with AsyncWebCrawler(config=self.browser_config, verbose=True) as crawler:
            self.crawler = crawler
            
            # Initialize with base URL
            urls_to_crawl = [(self.config.base_url, 0)]
            all_links = set()
            
            while urls_to_crawl and len(self.visited) < self.config.max_pages:
                current_batch = []
                
                # Process current depth level
                for url, depth in urls_to_crawl:
                    if (url not in self.visited and 
                        url not in self.failed and 
                        depth <= self.config.max_depth):
                        current_batch.append(url)
                
                if not current_batch:
                    break
                
                # Process batch of URLs
                tasks = [self.crawl_page(url) for url in current_batch[:10]]  # Process in batches
                results = await asyncio.gather(*tasks, return_exceptions=True)
                
                # Collect results and new links
                next_urls = []
                for result in results:
                    if isinstance(result, dict) and result:
                        self.extracted_docs[result['url']] = result
                        await self.save_document(result)
                        
                        # Add new links for next depth level
                        for link in result['links']:
                            if link not in all_links:
                                all_links.add(link)
                                next_urls.append((link, depth + 1))
                
                # Prepare next batch
                urls_to_crawl = [(url, d) for url, d in next_urls 
                               if url not in self.visited and url not in self.failed]
                
                # Rate limiting
                if self.config.delay > 0:
                    await asyncio.sleep(self.config.delay)
                
                logger.info(f"Processed {len(self.visited)} pages, {len(urls_to_crawl)} remaining")
        
        # Save summary
        await self._save_summary()
        
        return {
            'total_pages': len(self.extracted_docs),
            'failed_pages': len(self.failed),
            'output_directory': str(self.config.output_dir),
            'pages': list(self.extracted_docs.keys())
        }
    
    async def _save_summary(self):
        """Save crawling summary and index."""
        summary = {
            'crawl_info': {
                'base_url': self.config.base_url,
                'total_pages': len(self.extracted_docs),
                'failed_pages': len(self.failed),
                'crawled_at': datetime.now().isoformat()
            },
            'pages': [
                {
                    'title': doc['title'],
                    'url': doc['url'],
                    'word_count': doc['word_count'],
                    'filename': f"{self._clean_filename(doc['url'])}.md"
                }
                for doc in self.extracted_docs.values()
            ],
            'failed_urls': list(self.failed)
        }
        
        # Save as YAML
        summary_path = self.config.output_dir / 'crawl_summary.yaml'
        async with aiofiles.open(summary_path, 'w') as f:
            await f.write(yaml.dump(summary, default_flow_style=False))
        
        # Save as JSON for programmatic access
        json_path = self.config.output_dir / 'crawl_summary.json'
        async with aiofiles.open(json_path, 'w') as f:
            await f.write(json.dumps(summary, indent=2))
        
        logger.info(f"Summary saved to {summary_path}")

@click.command()
@click.argument('url')
@click.option('--output-dir', '-o', default='./extracted_docs', help='Output directory')
@click.option('--max-depth', '-d', default=3, help='Maximum crawl depth')
@click.option('--max-pages', '-p', default=100, help='Maximum pages to crawl')
@click.option('--delay', default=1.0, help='Delay between requests (seconds)')
@click.option('--strategy', default='cosine', type=click.Choice(['basic', 'cosine', 'llm']), 
              help='Content extraction strategy')
@click.option('--browser', default='chromium', type=click.Choice(['chromium', 'firefox', 'webkit']),
              help='Browser engine to use')
@click.option('--headless/--no-headless', default=True, help='Run browser in headless mode')
def main(url, output_dir, max_depth, max_pages, delay, strategy, browser, headless):
    """Extract documentation from a website using AI-powered crawling."""
    
    async def run_crawler():
        config = DocCrawlerConfig(
            base_url=url,
            output_dir=Path(output_dir),
            max_depth=max_depth,
            max_pages=max_pages,
            delay=delay,
            extract_strategy=strategy,
            browser_type=browser,
            headless=headless
        )
        
        extractor = DocumentationExtractor(config)
        
        logger.info(f"Starting documentation extraction from: {url}")
        logger.info(f"Output directory: {output_dir}")
        logger.info(f"Strategy: {strategy}, Max depth: {max_depth}, Max pages: {max_pages}")
        
        try:
            results = await extractor.crawl_documentation()
            
            logger.info("🎉 Documentation extraction completed!")
            logger.info(f"📄 Total pages extracted: {results['total_pages']}")
            logger.info(f"❌ Failed pages: {results['failed_pages']}")
            logger.info(f"📁 Output directory: {results['output_directory']}")
            
            click.echo("\n" + "="*50)
            click.echo("EXTRACTION COMPLETE")
            click.echo("="*50)
            click.echo(f"Pages extracted: {results['total_pages']}")
            click.echo(f"Output location: {results['output_directory']}")
            click.echo(f"Summary file: {Path(output_dir) / 'crawl_summary.yaml'}")
            
        except Exception as e:
            logger.error(f"Extraction failed: {str(e)}")
            click.echo(f"❌ Error: {str(e)}", err=True)
    
    # Run the async crawler
    asyncio.run(run_crawler())

if __name__ == '__main__':
    main()