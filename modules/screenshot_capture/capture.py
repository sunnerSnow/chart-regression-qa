from __future__ import annotations
import time
import re
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright
from logger import get_logger
from config import config

# Fix console encoding on Windows to prevent UnicodeEncodeError
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

log = get_logger("screenshot_capture")

class ScreenshotCapture:
    """Automate capturing screenshots from local and production environments using Playwright."""

    def __init__(self, data_dir: Path | str | None = None):
        # Store browser context data in a persistent directory so login state is saved
        self.data_dir = Path(data_dir or Path(".playwright_data"))
        self.local_context_dir = self.data_dir / "local"
        self.prod_context_dir = self.data_dir / "prod"

    def _crop_element(self, page, box, img_path: Path) -> bool:
        try:
            from PIL import Image
            dpr = page.evaluate("window.devicePixelRatio") or 1.0
            left = int(box['x'] * dpr)
            top = int(box['y'] * dpr)
            right = int((box['x'] + box['width']) * dpr)
            bottom = int((box['y'] + box['height']) * dpr)
            
            if right <= left or bottom <= top:
                log.warning("Invalid bounding box for cropping: %s", box)
                return False
                
            with Image.open(img_path) as img:
                cropped = img.crop((left, top, right, bottom))
                cropped.save(img_path)
            log.info("Successfully cropped screenshot to element boundaries: %s", img_path.name)
            return True
        except Exception as e:
            log.error("Failed to crop element screenshot: %s", e)
            return False

    def _get_url_template(self, url: str, stocks: list[str]) -> str:
        """Dynamically detect and replace the stock code in the URL with {stock}."""
        # 1. Try matching codes from our stock list
        for stock in stocks:
            if stock in url:
                log.info("Detected stock '%s' in current URL: %s", stock, url)
                return url.replace(stock, "{stock}")
        
        # 2. Try matching any 4 to 5 digit number as a fallback (common Taiwan stock code formats)
        match = re.search(r"\b\d{4,5}\b", url)
        if match:
            stock = match.group(0)
            log.info("Detected Taiwan stock code '%s' in current URL: %s", stock, url)
            return url.replace(stock, "{stock}")
            
        # 3. Try matching query parameter stock=XXXX
        match = re.search(r"stock=([^&/]+)", url)
        if match:
            stock = match.group(1)
            log.info("Detected stock query param '%s' in current URL: %s", stock, url)
            return url.replace(stock, "{stock}")

        log.warning("Could not automatically detect stock code in URL: %s. Using it as is.", url)
        return url

    def _inject_session(self, page, session_path: Path) -> bool:
        if not session_path.exists():
            return False
        try:
            import json
            from urllib.parse import urlparse
            
            data = json.loads(session_path.read_text(encoding="utf-8"))
            domain = urlparse(page.url).hostname
            
            # Inject Cookies
            cookies_str = data.get("cookies", "")
            if cookies_str:
                cookies = []
                for part in cookies_str.split(";"):
                    if "=" in part:
                        name, val = part.split("=", 1)
                        cookies.append({
                            "name": name.strip(),
                            "value": val.strip(),
                            "domain": domain,
                            "path": "/",
                        })
                if cookies:
                    page.context.add_cookies(cookies)
            
            # Inject LocalStorage
            local_storage = data.get("localStorage", {})
            if local_storage:
                page.evaluate(
                    "(data) => { Object.entries(data).forEach(([k, v]) => localStorage.setItem(k, v)); }",
                    local_storage
                )
            
            log.info("Successfully injected session to %s from %s", page.url, session_path.name)
            return True
        except Exception as e:
            log.error("Failed to inject session from %s: %s", session_path.name, e)
            return False

    def connect_via_cdp(self, p, cdp_url: str = "http://localhost:9222", capture_env: str = "both") -> tuple | None:
        """Connect to an existing Chrome browser via CDP and find the Local and Prod pages."""
        try:
            import urllib.request
            import json
            # Check if CDP port is open
            with urllib.request.urlopen(f"{cdp_url}/json", timeout=2) as response:
                pages_info = json.loads(response.read().decode())
        except Exception:
            # CDP is not open, normal case for default mode
            return None

        log.info("CDP port 9222 is open! Connecting to Chrome via CDP...")
        try:
            browser = p.chromium.connect_over_cdp(cdp_url)
            
            # Find the Local and Prod tabs among the open pages
            local_page = None
            prod_page = None
            
            # Find first context (CDP usually has exactly one context)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            
            local_hint = config.capture.local_url_hint
            prod_hint = config.capture.prod_url_hint
            for page in context.pages:
                url = page.url
                if (capture_env in ("both", "local")) and local_hint and local_hint in url:
                    local_page = page
                    log.info("Found Local page via CDP: %s", url)
                elif (capture_env in ("both", "prod")) and prod_hint and prod_hint in url:
                    prod_page = page
                    log.info("Found Production page via CDP: %s", url)

            # If not found, automatically open them in the user's Chrome!
            if (capture_env in ("both", "local")) and not local_page:
                log.info("Local tab not found. Automatically opening Local tab...")
                local_page = context.new_page()
                local_page.goto(config.capture.local_login_url)

            if (capture_env in ("both", "prod")) and not prod_page:
                log.info("Production tab not found. Automatically opening Production tab...")
                prod_page = context.new_page()
                prod_page.goto(config.capture.prod_login_url)
                
            return local_page, prod_page
        except Exception as e:
            log.error("Failed to connect over CDP: %s", e)
            return None


    def capture(
        self,
        indicator: str,
        stocks: list[str],
        output_dir: Path,
        wait_selector: str | None = None,
        wait_delay_ms: int = 3000,
        local_login_url: str | None = None,
        prod_login_url: str | None = None,
        capture_env: str = "both",
        use_cdp: bool = False,
    ) -> bool:
        """
        Launches local and production browsers, prompts user to login and navigate,
        then automatically captures screenshots for all target stocks.
        """
        # Resolve login URLs from config (.env) when not passed explicitly
        if local_login_url is None:
            local_login_url = config.capture.local_login_url
        if prod_login_url is None:
            prod_login_url = config.capture.prod_login_url

        output_dir.mkdir(parents=True, exist_ok=True)
        log.info("Starting automated screenshot capture for indicator '%s' (capture_env=%s, use_cdp=%s) ...", indicator, capture_env, use_cdp)
        log.info("Target stocks: %s", stocks)

        # Optional session injection files
        local_session_path = Path("local_session.json")
        prod_session_path = Path("prod_session.json")
        if not local_session_path.exists():
            local_session_path = output_dir / "local_session.json"
        if not prod_session_path.exists():
            prod_session_path = output_dir / "prod_session.json"
            
        has_local = local_session_path.exists()
        has_prod = prod_session_path.exists()
        if capture_env == 'local':
            use_injection = has_local
        elif capture_env == 'prod':
            use_injection = has_prod
        else:
            use_injection = has_local or has_prod

        with sync_playwright() as p:
            # Initialize contexts to None
            local_context = None
            prod_context = None
            
            # Helper to block font requests to prevent screenshot hanging issues
            def setup_routing(page):
                if not page:
                    return
                try:
                    page.route(re.compile(r"\.(woff2?|ttf|otf|eot)(\?.*)?$", re.IGNORECASE), lambda route: route.abort())
                    page.route(re.compile(r"fonts\.(googleapis|gstatic)\.com", re.IGNORECASE), lambda route: route.abort())
                except Exception as e:
                    log.warning("Failed to setup font routing: %s", e)
            
            # 1. First, check if we can connect to an already running Chrome via CDP (Method C)
            cdp_pages = None
            if use_cdp:
                cdp_pages = self.connect_via_cdp(p, capture_env=capture_env)
            if cdp_pages:
                local_page, prod_page = cdp_pages
                if capture_env in ('both', 'local'):
                    setup_routing(local_page)
                if capture_env in ('both', 'prod'):
                    setup_routing(prod_page)
                
                # Check targets.json in output_dir
                local_template = None
                prod_template = None
                targets_json_path = output_dir / "targets.json"
                if targets_json_path.exists():
                    try:
                        import json
                        targets_data = json.loads(targets_json_path.read_text(encoding="utf-8"))
                        local_template = targets_data.get("local_url_template")
                        prod_template = targets_data.get("prod_url_template")
                    except Exception:
                        pass
                
                print("\n" + "="*80)
                print("【成功連接您已開好的 Chrome 偵錯瀏覽器！】")
                if capture_env == 'local':
                    print("1. 請確認該 Chrome 視窗中的 Local 分頁已開啟並登入。")
                    print("2. 請將該分頁「直接導航至」您要測試的指標頁面（例如 2330 的圖表頁面）。")
                elif capture_env == 'prod':
                    print("1. 請確認該 Chrome 視窗中的 Pro 生產環境分頁已開啟並登入。")
                    print("2. 請將該分頁「直接導航至」您要測試的指標頁面（例如 2330 的圖表頁面）。")
                else:
                    print("1. 請確認該 Chrome 視窗中的 Local 與 Prod 分頁均已開啟並登入。")
                    print("2. 請將兩邊分頁「直接導航至」您要測試的指標頁面（例如 2330 的圖表頁面）。")
                print("3. 確認後，請回到此處按下 [Enter] 鍵繼續自動化截圖。")
                print("="*80 + "\n")
                
                input("請按 [Enter] 鍵以開始自動化抓取截圖...")
                
                if capture_env in ('both', 'local'):
                    current_local_url = local_page.url
                    log.info("Active CDP Local URL: %s", current_local_url)
                    local_template = local_template or self._get_url_template(current_local_url, stocks)
                    log.info("Using Local URL template: %s", local_template)

                if capture_env in ('both', 'prod'):
                    current_prod_url = prod_page.url
                    log.info("Active CDP Production URL: %s", current_prod_url)
                    prod_template = prod_template or self._get_url_template(current_prod_url, stocks)
                    log.info("Using Production URL template: %s", prod_template)
                
            else:
                # 2. Revert back to launching separate Playwright browser contexts
                # Configure browser launch options to bypass automation/bot detection
                launch_args = [
                    "--start-maximized",
                    "--disable-blink-features=AutomationControlled"
                ]
                
                if capture_env in ('both', 'local'):
                    # Launch Local browser context
                    log.info("Launching Local browser context at: %s", self.local_context_dir)
                    local_context = p.chromium.launch_persistent_context(
                        user_data_dir=str(self.local_context_dir.absolute()),
                        headless=False,
                        no_viewport=True,
                        args=launch_args,
                        ignore_default_args=["--enable-automation"],
                    )
                    local_page = local_context.pages[0] if local_context.pages else local_context.new_page()
                    setup_routing(local_page)
                    local_page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
                    local_page.goto(local_login_url)
                    
                    if local_session_path.exists():
                        self._inject_session(local_page, local_session_path)
                        local_page.reload()

                if capture_env in ('both', 'prod'):
                    # Launch Production browser context
                    log.info("Launching Production browser context at: %s", self.prod_context_dir)
                    prod_context = p.chromium.launch_persistent_context(
                        user_data_dir=str(self.prod_context_dir.absolute()),
                        headless=False,
                        no_viewport=True,
                        args=launch_args,
                        ignore_default_args=["--enable-automation"],
                    )
                    prod_page = prod_context.pages[0] if prod_context.pages else prod_context.new_page()
                    setup_routing(prod_page)
                    prod_page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
                    prod_page.goto(prod_login_url)
                    
                    if prod_session_path.exists():
                        self._inject_session(prod_page, prod_session_path)
                        prod_page.reload()

                # Resolve templates
                local_template = None
                prod_template = None
                
                # Check targets.json in output_dir
                targets_json_path = output_dir / "targets.json"
                if targets_json_path.exists():
                    try:
                        import json
                        targets_data = json.loads(targets_json_path.read_text(encoding="utf-8"))
                        local_template = targets_data.get("local_url_template")
                        prod_template = targets_data.get("prod_url_template")
                    except Exception:
                        pass

                if use_injection:
                    log.info("Session injection files found. Skipping manual login prompt.")
                    if capture_env in ('both', 'local') and not local_template:
                        log.error("Session injection needs 'local_url_template' in targets.json (with a {stock} placeholder).")
                        return False
                    if capture_env in ('both', 'prod') and not prod_template:
                        log.error("Session injection needs 'prod_url_template' in targets.json (with a {stock} placeholder).")
                        return False
                    log.info("Using Local URL template: %s", local_template)
                    if capture_env in ('both', 'prod'):
                        log.info("Using Production URL template: %s", prod_template)
                else:
                    # Prompt user to log in and navigate to the chart page
                    print("\n" + "="*80)
                    print("【自動化截圖登入與導航提示】")
                    if capture_env == 'local':
                        print("1. Log in inside the Chrome window that just opened.")
                        print("2. Navigate directly to the chart page for this indicator.")
                        print("   (e.g. %s...)" % (local_login_url or "your local site"))
                    elif capture_env == 'prod':
                        print("1. Log in inside the Chrome window that just opened.")
                        print("2. Navigate directly to the chart page for this indicator.")
                        print("   (e.g. %s...)" % (prod_login_url or "your reference site"))
                    else:
                        print("1. Log in inside both Chrome windows that just opened.")
                        print("2. Navigate both windows directly to the chart page for this indicator.")
                        print("   (Local: %s...  Reference: %s...)" % (local_login_url or "local", prod_login_url or "reference"))
                    print("3. 確認網頁都已顯示該指標圖表後，請回到此終端機視窗，按下 [Enter] 鍵繼續。")
                    print("="*80 + "\n")

                    input("請按 [Enter] 鍵以開始自動化抓取截圖...")

                    # Capture the current URLs to construct the template
                    if capture_env in ('both', 'local'):
                        current_local_url = local_page.url
                        log.info("Active Local URL: %s", current_local_url)
                        local_template = self._get_url_template(current_local_url, stocks)

                    if capture_env in ('both', 'prod'):
                        current_prod_url = prod_page.url
                        log.info("Active Production URL: %s", current_prod_url)
                        prod_template = self._get_url_template(current_prod_url, stocks)

            if capture_env in ('both', 'local'):
                log.info("Final Local URL template: %s", local_template)
            if capture_env in ('both', 'prod'):
                log.info("Final Production URL template: %s", prod_template)

            # Loop through all stocks and capture screenshots
            for i, stock in enumerate(stocks, 1):
                log.info("[%d/%d] Processing stock %s ...", i, len(stocks), stock)

                if capture_env in ('both', 'local'):
                    target_local_url = local_template.replace("{stock}", stock)
                if capture_env in ('both', 'prod'):
                    target_prod_url = prod_template.replace("{stock}", stock)

                # Navigate and capture local
                if capture_env in ('both', 'local'):
                    try:
                        log.info("Navigating Local browser to: %s", target_local_url)
                        local_page.goto(target_local_url)
                        
                        # Hijack document.fonts.ready to prevent Playwright screenshot from hanging on font downloads
                        try:
                            local_page.evaluate("try { Object.defineProperty(document.fonts, 'ready', { get: () => Promise.resolve() }); } catch(e) {}")
                        except Exception:
                            pass
                            
                        if wait_selector:
                            try:
                                local_page.wait_for_selector(wait_selector, timeout=10000)
                            except Exception:
                                log.warning("Timeout waiting for selector '%s' on local", wait_selector)
                        
                        time.sleep(wait_delay_ms / 1000.0) # Render buffer delay

                        local_img_path = output_dir / f"{stock}__local.png"
                        
                        # Capture element using viewport screenshot + Pillow cropping to bypass Playwright's locator.screenshot stability hang
                        captured = False
                        if wait_selector:
                            try:
                                # Scroll element into view (handles Playwright-specific has-text syntax)
                                local_page.evaluate(r"""(sel) => {
                                    let el;
                                    if (sel.includes(':has-text')) {
                                        const match = sel.match(/^([^:]+):has-text\("([^"]+)"\)$/);
                                        if (match) {
                                            const baseSel = match[1];
                                            const text = match[2];
                                            el = Array.from(document.querySelectorAll(baseSel)).find(e => e.textContent && e.textContent.includes(text));
                                        }
                                    } else {
                                        el = document.querySelector(sel);
                                    }
                                    if (el) el.scrollIntoView({ block: 'center' });
                                }""", wait_selector)
                                time.sleep(1.0) # wait a moment for scroll to settle
                                
                                loc = local_page.locator(wait_selector).first
                                box = loc.bounding_box()
                                if box:
                                    # Take viewport screenshot
                                    local_page.screenshot(path=str(local_img_path), timeout=5000)
                                    # Crop to bounding box
                                    if self._crop_element(local_page, box, local_img_path):
                                        captured = True
                                else:
                                    log.warning("Could not get bounding box for selector '%s' on local", wait_selector)
                            except Exception as screenshot_err:
                                log.warning("Failed cropped screenshot on local: %s. Falling back to full page screenshot.", screenshot_err)
                        
                        if not captured:
                            local_page.screenshot(path=str(local_img_path), timeout=5000)
                            log.info("Saved local full page screenshot to %s", local_img_path)

                    except Exception as e:
                        log.error("Failed to capture local screenshot for stock %s: %s", stock, e)

                # Navigate and capture prod
                if capture_env in ('both', 'prod'):
                    try:
                        log.info("Navigating Production browser to: %s", target_prod_url)
                        prod_page.goto(target_prod_url)
                        
                        # Hijack document.fonts.ready on prod too
                        try:
                            prod_page.evaluate("try { Object.defineProperty(document.fonts, 'ready', { get: () => Promise.resolve() }); } catch(e) {}")
                        except Exception:
                            pass
                            
                        if wait_selector:
                            try:
                                prod_page.wait_for_selector(wait_selector, timeout=10000)
                            except Exception:
                                log.warning("Timeout waiting for selector '%s' on prod", wait_selector)
                        
                        time.sleep(wait_delay_ms / 1000.0) # Render buffer delay

                        prod_img_path = output_dir / f"{stock}__prod.png"
                        
                        # Capture element using viewport screenshot + Pillow cropping to bypass Playwright's locator.screenshot stability hang
                        captured = False
                        if wait_selector:
                            try:
                                # Scroll element into view (handles Playwright-specific has-text syntax)
                                prod_page.evaluate(r"""(sel) => {
                                    let el;
                                    if (sel.includes(':has-text')) {
                                        const match = sel.match(/^([^:]+):has-text\("([^"]+)"\)$/);
                                        if (match) {
                                            const baseSel = match[1];
                                            const text = match[2];
                                            el = Array.from(document.querySelectorAll(baseSel)).find(e => e.textContent && e.textContent.includes(text));
                                        }
                                    } else {
                                        el = document.querySelector(sel);
                                    }
                                    if (el) el.scrollIntoView({ block: 'center' });
                                }""", wait_selector)
                                time.sleep(1.0) # wait a moment for scroll to settle
                                
                                loc = prod_page.locator(wait_selector).first
                                box = loc.bounding_box()
                                if box:
                                    # Take viewport screenshot
                                    prod_page.screenshot(path=str(prod_img_path), timeout=5000)
                                    # Crop to bounding box
                                    if self._crop_element(prod_page, box, prod_img_path):
                                        captured = True
                                else:
                                    log.warning("Could not get bounding box for selector '%s' on prod", wait_selector)
                            except Exception as screenshot_err:
                                log.warning("Failed cropped screenshot on prod: %s. Falling back to full page screenshot.", screenshot_err)
                        
                        if not captured:
                            prod_page.screenshot(path=str(prod_img_path), timeout=5000)
                            log.info("Saved prod full page screenshot to %s", prod_img_path)

                    except Exception as e:
                        log.error("Failed to capture production screenshot for stock %s: %s", stock, e)

            # Cleanup
            if local_context:
                local_context.close()
            if prod_context:
                prod_context.close()
            log.info("Screenshot capture process finished.")
            return True
