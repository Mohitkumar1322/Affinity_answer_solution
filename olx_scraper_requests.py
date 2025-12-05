#!/usr/bin/env python3

import argparse
import time
import re
from urllib.parse import urljoin
import pandas as pd
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager

SCROLL_PAUSE = 0.9
INITIAL_WAIT = 2.0
PAGE_LOAD_WAIT = 1.8
ITEM_LOAD_WAIT = 0.9

def create_driver(headless=True):
    opts = Options()
    if headless:
        opts.add_argument("--headless")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--window-size=1920,1080")
    opts.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0 Safari/537.36")
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=opts)
    return driver

def scroll_to_bottom(driver, timeout_seconds=10):
    last_height = driver.execute_script("return document.body.scrollHeight")
    start = time.time()
    while True:
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(SCROLL_PAUSE)
        new_height = driver.execute_script("return document.body.scrollHeight")
        if new_height == last_height:
            time.sleep(0.5)
            new_height2 = driver.execute_script("return document.body.scrollHeight")
            if new_height2 == last_height:
                break
            else:
                last_height = new_height2
        else:
            last_height = new_height
        if time.time() - start > timeout_seconds:
            break

def collect_listing_links_with_anchor_text(driver, base_url, max_links=200):
    anchors = driver.find_elements(By.XPATH, "//a[@href]")
    results = []
    seen = set()
    for a in anchors:
        href = a.get_attribute("href")
        if not href:
            continue
        href = href.split('?')[0]
        if not href.startswith("http"):
            href = urljoin(base_url, href)
        if '/item/' in href or '/items/' in href:
            if href not in seen:
                seen.add(href)
                text = a.text.strip()
                results.append((href, text))
                if len(results) >= max_links:
                    break
    return results

def parse_anchor_text_preview(anchor_text):
    txt = (anchor_text or "").strip()
    if not txt:
        return None, None
    price_match = re.search(r'(₹\s?[\d,]+(?:\.\d+)?)', txt)
    price = price_match.group(1) if price_match else None
    title = txt
    if price:
        title = title.replace(price, '').strip()
    title = re.sub(r'\b(FEATURED|TODAY|YESTERDAY|NEW|LATEST)\b', '', title, flags=re.I).strip()
    title = re.sub(r'\s+[A-Z]{2,}\s*\d{0,2}.*$', '', title).strip()
    title = re.sub(r'\s{2,}', ' ', title).strip()
    if title == '':
        title = None
    return title, price

def extract_from_listing_by_visit(driver, url):
    rec = {"url": url, "title": None, "price": None, "description": None}
    try:
        driver.get(url)
    except Exception:
        return rec
    time.sleep(PAGE_LOAD_WAIT)

    title = None
    try:
        h1s = driver.find_elements(By.XPATH, "//h1")
        if h1s and h1s[0].text.strip():
            title = h1s[0].text.strip()
    except Exception:
        title = None

    if not title:
        try:
            candidates = driver.find_elements(By.XPATH, "//h2 | //div[contains(@class,'title')] | //div[contains(@class,'AdTitle')] | //div[contains(@class,'ad-title')]")
            for c in candidates:
                t = c.text.strip()
                if t and 3 < len(t) < 500:
                    title = t
                    break
        except Exception:
            title = None

    price = None
    try:
        price_candidates = driver.find_elements(By.XPATH, "//*[contains(text(),'₹') or contains(text(),'INR') or contains(@class,'price') or contains(@data-testid,'ad-price')]")
        for pc in price_candidates:
            txt = pc.text.strip()
            if '₹' in txt or 'INR' in txt or any(ch.isdigit() for ch in txt):
                price = txt.splitlines()[0].strip()
                if len(price) < 200:
                    break
    except Exception:
        price = None

    description = None
    try:
        desc_candidates = driver.find_elements(By.XPATH, "//div[contains(@class,'description') or contains(@data-aut-id,'itemDescription') or contains(@id,'description') or contains(@class,'AdDescription')]")
        for d in desc_candidates:
            txt = d.text.strip()
            if txt and len(txt) > 10:
                description = txt
                break
    except Exception:
        description = None

    if not description:
        try:
            meta = driver.find_elements(By.XPATH, "//meta[@name='description']")
            if meta and meta[0].get_attribute("content"):
                description = meta[0].get_attribute("content").strip()
        except Exception:
            pass

    if not description:
        try:
            ps = driver.find_elements(By.XPATH, "//p")
            for p in ps:
                txt = p.text.strip()
                if txt and len(txt) > 40:
                    description = txt
                    break
        except Exception:
            description = None

    rec["title"] = title
    rec["price"] = price
    rec["description"] = description
    return rec

def scrape_search_page(url, headless=True, max_listings=200, out_path="olx_results.csv", debug=False):
    driver = create_driver(headless=headless)
    try:
        driver.get(url)
        time.sleep(INITIAL_WAIT)
        scroll_to_bottom(driver, timeout_seconds=10)
        links = collect_listing_links_with_anchor_text(driver, url, max_links=max_listings)

        if not links:
            scroll_to_bottom(driver, timeout_seconds=25)
            time.sleep(2.0)
            links = collect_listing_links_with_anchor_text(driver, url, max_links=max_listings)

        results = []
        count = 0
        for href, anchor_text in links:
            count += 1
            title_preview, price_preview = parse_anchor_text_preview(anchor_text)
            if title_preview or price_preview:
                rec = {"url": href, "title": title_preview, "price": price_preview, "description": None}
                results.append(rec)
                continue
            rec = extract_from_listing_by_visit(driver, href)
            results.append(rec)
            time.sleep(ITEM_LOAD_WAIT)
            if count >= max_listings:
                break

        df = pd.DataFrame(results)
        for col in ["title", "price", "description"]:
            if col in df.columns:
                df[col] = df[col].astype(str).replace("None", "", regex=False).str.replace(r'\s+', ' ', regex=True).str.strip()

        df.to_csv(out_path, index=False)
        if out_path.lower().endswith(".csv"):
            tsv_out = out_path[:-4] + ".tsv"
        else:
            tsv_out = out_path + ".tsv"
        df.to_csv(tsv_out, index=False, sep="\t")

        if debug:
            print(df.head(20).to_string(index=False))
        return df
    finally:
        driver.quit()

def main():
    parser = argparse.ArgumentParser(description="OLX search scraper (Selenium)")
    parser.add_argument("url")
    parser.add_argument("--headless", default="True")
    parser.add_argument("--max-listings", type=int, default=200)
    parser.add_argument("--out", default="olx_results.csv")
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    headless_flag = args.headless.lower() in ("1", "true", "yes", "y", "t")
    scrape_search_page(args.url, headless=headless_flag, max_listings=args.max_listings, out_path=args.out, debug=args.debug)

if __name__ == "__main__":
    main()
