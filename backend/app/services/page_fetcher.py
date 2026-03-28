"""
page_fetcher.py
───────────────
Fetches fully-rendered HTML from a URL using Playwright (async).
Includes SSRF validation and short-lived caching for performance.
"""

import asyncio
import base64
import logging
import time
from urllib.parse import urlparse

from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout

logger = logging.getLogger(__name__)

_TIMEOUT_MS: int = 30_000
_CACHE_TTL_SEC: int = 600  # 10 minutes

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)

# Simple in-memory cache: { "url:type": (timestamp, data) }
_FETCH_CACHE: dict = {}

def _get_from_cache(cache_key: str):
    if cache_key in _FETCH_CACHE:
        timestamp, data = _FETCH_CACHE[cache_key]
        if time.time() - timestamp < _CACHE_TTL_SEC:
            logger.info("Cache hit for %s", cache_key)
            return data
        else:
            del _FETCH_CACHE[cache_key]
    return None

def _set_in_cache(cache_key: str, data):
    _FETCH_CACHE[cache_key] = (time.time(), data)


def _validate_url_ssrf(url: str) -> str:
    """Ensure URL does not point to local/private network resources."""
    parsed = urlparse(url)
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise ValueError("Invalid URL structure.")
    
    blocked = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
    if hostname in blocked or hostname.endswith(".local"):
        raise ValueError("Localhost/private URLs are blocked for security.")
    
    if hostname.startswith("192.168.") or hostname.startswith("10.") or hostname.startswith("169.254."):
        raise ValueError("Private IP ranges are blocked for security.")
    
    return url

# File extensions for static assets — we skip these in API interception.
_STATIC_EXTS = frozenset([
    ".js", ".css", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico",
    ".woff", ".woff2", ".ttf", ".eot", ".map", ".webp", ".avif",
    ".mp4", ".mp3", ".ogg", ".webm",
])

_SKIP_RESOURCE_TYPES = frozenset([
    "stylesheet", "image", "media", "font",
])

def _is_capturable_request(resource_type: str, url: str, content_type: str = "") -> bool:
    parsed = urlparse(url)
    path = parsed.path.lower()
    for ext in _STATIC_EXTS:
        if path.endswith(ext): return False
    if resource_type in _SKIP_RESOURCE_TYPES: return False
    
    ct = content_type.lower().split(";")[0].strip()
    if resource_type in ("xhr", "fetch", "websocket", "eventsource", "other"): return True
    
    api_content_types = {
        "application/json", "text/json", "application/xml", "text/xml",
        "application/graphql-response+json", "application/x-www-form-urlencoded",
        "multipart/form-data", "text/event-stream", "application/grpc-web",
        "application/protobuf",
    }
    if ct in api_content_types: return True
    
    api_patterns = ["/api/", "/v1/", "/v2/", "/v3/", "/graphql", "/rest/", "/rpc/", "/json", "/data/", "/_next/data/"]
    if any(p in path for p in api_patterns): return True
    return False

def _get_domain(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    parts = host.split(".")
    if len(parts) > 2: return ".".join(parts[-2:])
    return host

async def fetch_page(url: str, *, timeout_ms: int = _TIMEOUT_MS) -> str:
    _validate_url_ssrf(url)
    cache_key = f"{url}:html"
    cached = _get_from_cache(cache_key)
    if cached: return cached

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            context = await browser.new_context(user_agent=_USER_AGENT, viewport={"width": 1280, "height": 800})
            page = await context.new_page()
            logger.info("Fetching URL (async): %s", url)
            
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            except PlaywrightTimeout as exc:
                raise TimeoutError(f"Page load timed out after {timeout_ms}ms for {url}") from exc
            except Exception as exc:
                raise ConnectionError(f"Could not reach {url}: {exc}") from exc
                
            await page.wait_for_timeout(1500)
            html = await page.content()
            _set_in_cache(cache_key, html)
            return html
        finally:
            await browser.close()


async def fetch_page_with_network(url: str, *, timeout_ms: int = _TIMEOUT_MS) -> dict:
    _validate_url_ssrf(url)
    cache_key = f"{url}:network"
    cached = _get_from_cache(cache_key)
    if cached: return cached

    api_calls: list[dict] = []
    site_domain = _get_domain(url)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            context = await browser.new_context(user_agent=_USER_AGENT, viewport={"width": 1280, "height": 800})
            page = await context.new_page()
            
            async def on_response(response):
                try:
                    req = response.request
                    resource_type = req.resource_type
                    req_url = req.url
                    content_type = response.headers.get("content-type", "")
                    
                    if not _is_capturable_request(resource_type, req_url, content_type):
                        return
                        
                    req_domain = _get_domain(req_url)
                    is_third_party = req_domain != site_domain
                    
                    body_preview = ""
                    try:
                        body_bytes = await response.body()
                        body_preview = body_bytes.decode("utf-8", errors="replace")[:2000]
                    except Exception:
                        body_preview = "(could not read body)"
                        
                    post_data = None
                    if req.method in ("POST", "PUT", "PATCH"):
                        try:
                            post_data = req.post_data
                            if post_data and len(post_data) > 1000:
                                post_data = post_data[:1000] + "..."
                        except Exception:
                            pass
                            
                    api_calls.append({
                        "method": req.method,
                        "url": req_url,
                        "status": response.status,
                        "content_type": content_type.split(";")[0].strip(),
                        "resource_type": resource_type,
                        "response_preview": body_preview,
                        "is_third_party": is_third_party,
                        "post_data": post_data,
                    })
                except Exception:
                    pass

            page.on("response", on_response)
            
            logger.info("Fetching URL with network interception (async): %s", url)
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            except Exception as exc:
                raise ConnectionError(f"Error fetching {url}: {exc}") from exc
                
            await page.wait_for_timeout(3000)
            html = await page.content()
            
            result = {"html": html, "api_calls": api_calls}
            _set_in_cache(cache_key, result)
            return result
        finally:
            await browser.close()


async def fetch_screenshot(url: str, *, timeout_ms: int = _TIMEOUT_MS) -> dict:
    _validate_url_ssrf(url)
    cache_key = f"{url}:screenshot"
    cached = _get_from_cache(cache_key)
    if cached: return cached

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            vw, vh = 1280, 800
            context = await browser.new_context(user_agent=_USER_AGENT, viewport={"width": vw, "height": vh})
            page = await context.new_page()

            try:
                await page.goto(url, wait_until="networkidle", timeout=timeout_ms)
            except PlaywrightTimeout:
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                except Exception as exc:
                    raise TimeoutError(f"Page load timed out after {timeout_ms}ms for {url}") from exc
            except Exception as exc:
                raise ConnectionError(f"Could not reach {url}: {exc}") from exc

            # Trigger lazy loading by scrolling
            await page.evaluate('''async () => {
                const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
                for (let i = 0; i < document.body.scrollHeight; i += 800) {
                    window.scrollTo(0, i);
                    await delay(100);
                }
                window.scrollTo(0, 0);
            }''')

            await page.wait_for_timeout(3000)

            screenshot_bytes = await page.screenshot(full_page=True)
            b64 = base64.b64encode(screenshot_bytes).decode("utf-8")

            elements = await page.evaluate('''() => {
                const SKIP = new Set(['SCRIPT','STYLE','NOSCRIPT','META','LINK','HEAD','BR','HR','SVG','PATH','IFRAME']);
                const results = [];
                const seen = new Set();

                function buildSelector(el) {
                    if (el.id) return '#' + CSS.escape(el.id);
                    let sel = el.tagName.toLowerCase();
                    if (el.classList.length > 0) {
                        sel += '.' + Array.from(el.classList).map(c => CSS.escape(c)).join('.');
                    }
                    const parent = el.parentElement;
                    if (parent) {
                        const siblings = Array.from(parent.children).filter(s => {
                            if (s.tagName !== el.tagName) return false;
                            if (el.classList.length === 0) return true;
                            return s.className === el.className;
                        });
                        if (siblings.length > 1) {
                            const idx = siblings.indexOf(el) + 1;
                            sel += ':nth-of-type(' + idx + ')';
                        }
                    }
                    return sel;
                }

                const scrollY = window.scrollY || window.pageYOffset;
                const scrollX = window.scrollX || window.pageXOffset;

                const allEls = document.querySelectorAll(
                    'a, div, li, article, section, tr, td, span, p, ' +
                    'h1, h2, h3, h4, h5, h6, figure, img, ul, ol, table, ' +
                    'main, aside, blockquote, dl, dt, dd'
                );
                for (const el of allEls) {
                    if (SKIP.has(el.tagName)) continue;
                    const rect = el.getBoundingClientRect();
                    if (rect.width < 20 || rect.height < 10) continue;

                    const text = (el.textContent || '').trim().substring(0, 60);
                    if (!text && el.tagName !== 'IMG') continue;

                    const selector = buildSelector(el);
                    const absX = Math.round(rect.x + scrollX);
                    const absY = Math.round(rect.y + scrollY);
                    const w = Math.round(rect.width);
                    const h = Math.round(rect.height);

                    const key = absX + ':' + absY + ':' + w + ':' + h;
                    if (seen.has(key)) continue;
                    seen.add(key);

                    results.push({
                        x: absX, y: absY, w: w, h: h,
                        selector: selector,
                        tag: el.tagName.toLowerCase(),
                        text: text
                    });
                }

                return {
                    elements: results,
                    pageHeight: Math.max(
                        document.body.scrollHeight,
                        document.documentElement.scrollHeight
                    )
                };
            }''')

            page_height = elements.get("pageHeight", vh)
            element_list = elements.get("elements", [])

            result = {
                "screenshot": b64,
                "elements": element_list,
                "viewport": {"width": vw, "height": vh},
                "pageHeight": page_height,
            }
            _set_in_cache(cache_key, result)
            return result
        finally:
            await browser.close()
