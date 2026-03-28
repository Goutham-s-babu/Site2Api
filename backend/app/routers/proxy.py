"""
proxy.py – Proxy Router for Live Site Preview
─────────────────────────────────────────────
Proxies a website's HTML and injects a <base> tag so relative assets
load correctly in an iframe.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import urljoin

import httpx
from fastapi import APIRouter, HTTPException, Query, Response

from app.utils.helpers import is_valid_url, encodeURIComponent

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["Proxy"])


@router.get("/proxy", summary="Proxy a website for live preview")
async def proxy_page(
    url: str = Query(..., description="Target webpage URL to proxy."),
) -> Response:
    """Fetch the raw HTML of a website and inject a <base> tag so the browser
    can resolve relative links (images, styles, scripts) correctly.
    """
    if not is_valid_url(url):
        raise HTTPException(status_code=400, detail=f"Invalid URL: {url}")

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=15.0) as client:
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/125.0.0.0 Safari/537.36"
                )
            }
            res = await client.get(url, headers=headers)
            res.raise_for_status()
            
            html = res.text
            content_type = res.headers.get("content-type", "text/html")
            
            # ── Link Rewriting & Script Injection ────────────────────────
            if "text/html" in content_type:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(html, "html.parser")
                
                # 1. Inject <base> tag
                base_tag = soup.new_tag("base", href=url)
                if soup.head:
                    soup.head.insert(0, base_tag)
                else:
                    head = soup.new_tag("head")
                    head.append(base_tag)
                    soup.insert(0, head)

                # 2. Rewrite <a> tags to stay in proxy
                for a in soup.find_all("a", href=True):
                    original_href = a["href"]
                    # Skip anchor links and javascript
                    if original_href.startswith(("#", "javascript:", "mailto:", "tel:")):
                        continue
                    
                    try:
                        # Ensure we get an absolute URL from whatever was in the href
                        absolute_url = urljoin(url, original_href)
                        from urllib.parse import quote
                        safe_url = quote(absolute_url, safe="")
                        # Use absolute backend URL so <base> tag doesn't interfere
                        a["href"] = f"http://localhost:8000/api/proxy?url={safe_url}"
                    except Exception as e:
                        logger.warning(f"Failed to rewrite link {original_href}: {e}")
                        continue

                # 3. Inject Selector Script
                selector_script = soup.new_tag("script")
                selector_script.string = """
                    window.SELECTOR_MODE = false;
                    
                    window.addEventListener('message', (event) => {
                        if (event.data.type === 'TOGGLE_SELECTOR') {
                            window.SELECTOR_MODE = event.data.active;
                            document.body.style.cursor = window.SELECTOR_MODE ? 'crosshair' : 'default';
                        }
                    });

                    document.addEventListener('mouseover', (e) => {
                        if (window.SELECTOR_MODE) {
                            e.stopPropagation();
                            const target = e.target;
                            
                            // Save original outline
                            target.dataset.origOutline = target.style.outline || '';
                            target.dataset.origOutlineOffset = target.style.outlineOffset || '';
                            
                            target.style.outline = '2px solid #3ecf8e';
                            target.style.outlineOffset = '-2px';
                            
                            window.parent.postMessage({
                                type: 'ELEMENT_HOVERED',
                                path: getDomPath(target),
                                selector: getCssSelector(target)
                            }, '*');
                        }
                    }, { capture: true });

                    document.addEventListener('mouseout', (e) => {
                        if (window.SELECTOR_MODE) {
                            e.stopPropagation();
                            const target = e.target;
                            target.style.outline = target.dataset.origOutline || '';
                            target.style.outlineOffset = target.dataset.origOutlineOffset || '';
                            
                            window.parent.postMessage({
                                type: 'ELEMENT_UNHOVERED'
                            }, '*');
                        }
                    }, { capture: true });

                    document.addEventListener('click', (e) => {
                        if (window.SELECTOR_MODE) {
                            e.preventDefault();
                            e.stopPropagation();
                            
                            const target = e.target;
                            const selector = getCssSelector(target);
                            
                            window.parent.postMessage({
                                type: 'ELEMENT_SELECTED',
                                selector: selector
                            }, '*');
                        }
                    }, { capture: true });

                    function getDomPath(el) {
                        const path = [];
                        while (el && el.nodeType === Node.ELEMENT_NODE && el.nodeName.toLowerCase() !== 'html') {
                            let name = el.nodeName.toLowerCase();
                            if (el.id) {
                                name += '#' + el.id;
                            } else if (el.className && typeof el.className === 'string') {
                                const cls = el.className.trim().split(/\\s+/)[0];
                                if (cls) name += '.' + cls;
                            }
                            path.unshift(name);
                            el = el.parentNode;
                        }
                        return path;
                    }

                    function getCssSelector(el) {
                        if (!(el instanceof Element)) return;
                        const path = [];
                        while (el.nodeType === Node.ELEMENT_NODE) {
                            let selector = el.nodeName.toLowerCase();
                            if (el.id) {
                                selector += '#' + el.id;
                                path.unshift(selector);
                                break;
                            } else {
                                let sib = el, nth = 1;
                                while (sib = sib.previousElementSibling) {
                                    if (sib.nodeName.toLowerCase() == selector) nth++;
                                }
                                if (nth != 1) selector += ":nth-of-type("+nth+")";
                            }
                            path.unshift(selector);
                            el = el.parentNode;
                        }
                        return path.join(" > ");
                    }
                """
                if soup.body:
                    soup.body.append(selector_script)
                else:
                    soup.append(selector_script)

                html = str(soup)

            return Response(content=html, media_type=content_type)

    except httpx.HTTPStatusError as exc:
        logger.error("Proxy error for %s: %s", url, exc)
        raise HTTPException(status_code=exc.response.status_code, detail=f"Target site returned error: {exc}")
    except Exception as exc:
        logger.error("Unexpected proxy error for %s: %s", url, exc)
        raise HTTPException(status_code=502, detail=f"Could not proxy {url}: {exc}")
