import os
import re
import sqlite3
import time

import pandas as pd
import streamlit as st
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By

# ------------------------------------------------------------------
# CONFIG
# ------------------------------------------------------------------
DB_PATH = "data.db"
RAW_DIR = "raw_data" 

URL_DAKAR_AUTO = "https://dakar-auto.com/senegal/voitures-4?&page={}"
URL_GAARAAS = "https://www.gaaraas.com/fr/users/dakar-auto?page={}"

KOBO_URL = "https://ee.kobotoolbox.org/x/zrTun8iT"  
GFORM_URL = "https://docs.google.com/forms/d/e/1FAIpQLSdxswzsXnUuweVOWs_T6xLXnCQLoy4Cke-lZl8YTTfr2D5crQ/viewform?usp=sharing&ouid=114551497842947446742" 

COLUMNS = {
    "dakar_auto": ["brand", "model", "year", "condition", "price", "mileage",
                   "transmission", "fuel", "owner", "image_url", "category"],
    "gaaraas": ["brand", "model", "year", "price", "mileage", "gearbox", "region"],
}


# ------------------------------------------------------------------
# BASE DE DONNÉES (SQLite)
# ------------------------------------------------------------------
def save_to_db(df: pd.DataFrame, table: str):
    """Add row"""
    with sqlite3.connect(DB_PATH) as conn:
        df.to_sql(table, conn, if_exists="append", index=False)


def load_from_db(table: str) -> pd.DataFrame:
    try:
        with sqlite3.connect(DB_PATH) as conn:
            return pd.read_sql(f"SELECT * FROM {table}", conn)
    except Exception:
        return pd.DataFrame(columns=COLUMNS[table])


# ------------------------------------------------------------------
# SELENIUM 
# ------------------------------------------------------------------
TWO_WORD_BRANDS = ["Land Rover", "Range Rover", "Alfa Romeo", "Aston Martin", "Rolls Royce"]
GEARBOXES = ["Automatique", "Manuelle"]


def get_driver():
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    # Streamlit Cloud (packages.txt : chromium + chromium-driver)
    if os.path.exists("/usr/bin/chromium"):
        options.binary_location = "/usr/bin/chromium"
        return webdriver.Chrome(service=Service("/usr/bin/chromedriver"), options=options)
    return webdriver.Chrome(options=options)


def split_title(title: str):
    """'Hyundai Tuckson 2013' -> ('Hyundai', 'Tuckson', '2013')
    '2008 Land Rover Range Rover' -> ('Land Rover', 'Range Rover', '2008')
    L'annee peut etre a la fin (Dakar-Auto), au debut (Gaaraas) ou absente."""
    words = title.split()
    year = None
    if words and re.fullmatch(r"(19|20)\d{2}", words[-1]):
        year = words.pop()
    elif words and re.fullmatch(r"(19|20)\d{2}", words[0]):
        year = words.pop(0)
    name = " ".join(words)
    for b in TWO_WORD_BRANDS:
        if name.lower().startswith(b.lower() + " "):
            return b, name[len(b):].strip(), year
    parts = name.split(" ", 1)
    return parts[0], (parts[1] if len(parts) > 1 else None), year


def parse_dakar_auto_card(container):
    title = container.find_element(By.CSS_SELECTOR, "h2.listing-card__header__title.mb-md-2.mb-0").text
    brand, model, year = split_title(title)

    condition = container.find_element(
        By.CSS_SELECTOR, "small.badge.badge-pill.badge-primary.ml-2").text
    
    category = container.find_element(
        By.CSS_SELECTOR, "h4.listing-card__header__category").text.replace(condition, "").strip()


    attrs = [li.text.strip() for li in container.find_elements(By.TAG_NAME, "li")]
    mileage = next((a for a in attrs if re.fullmatch(r"[\d\s]+km", a)), None)
    transmission = next((a for a in attrs if a in GEARBOXES), None)
    last = attrs[-1] if attrs else None
    fuel = last if last and last not in GEARBOXES and last != mileage \
        and not last.startswith("Ref") else None

    return {
        "brand": brand,
        "model": model,
        "year": year,
        "condition": condition,
        "price": container.find_element(By.CSS_SELECTOR, "h3.listing-card__header__price").text,
        "mileage": mileage,
        "transmission": transmission,
        "fuel": fuel,
        # replace(..., 1) et non strip('Par ') : strip retire des LETTRES
        # (P, a, r) et abimerait des noms comme "Plateform"
        "owner": container.find_element(By.CSS_SELECTOR, "p.time-author.m-0").text.replace("Par ", "", 1),
        "image_url": container.find_element(By.CSS_SELECTOR, "img.img-fluid").get_attribute("src"),
        "category": category,
    }


def scrape_dakar_auto(n_pages: int) -> pd.DataFrame:
    driver = get_driver()
    rows = []
    try:
        for page in range(1, n_pages + 1):
            driver.get(URL_DAKAR_AUTO.format(page))
            time.sleep(2)
            containers = driver.find_elements(By.CSS_SELECTOR, "[class='listing-card']")
            if not containers:
                break
            for container in containers:
                try:
                    rows.append(parse_dakar_auto_card(container))
                except Exception:
                    continue  
    finally:
        driver.quit()
    return pd.DataFrame(rows, columns=COLUMNS["dakar_auto"])


def parse_gaaraas_card(container):
    title = container.find_element(By.CSS_SELECTOR, "div.specification-section h4").text
    brand, model, year = split_title(title)
    return {
        "brand": brand,
        "model": model,
        "year": year,
        "price": container.find_element(By.CSS_SELECTOR, "span.price").text,
        "mileage": container.find_element(By.CSS_SELECTOR, "div.ad-vehicle-mileage").text,
        "gearbox": container.find_element(By.CSS_SELECTOR, "div.transmission span").text,
        "region": container.find_element(By.CSS_SELECTOR, "div.location").text,
    }


def scrape_gaaraas(n_pages: int) -> pd.DataFrame:
    driver = get_driver()
    rows = []
    try:
        for page in range(1, n_pages + 1):
            driver.get(URL_GAARAAS.format(page))
            time.sleep(2)
            containers = driver.find_elements(By.CSS_SELECTOR, "[class ='common-ad-card ']")
            if not containers:
                break  
            for container in containers:
                try:
                    rows.append(parse_gaaraas_card(container))
                except Exception:
                    continue
    finally:
        driver.quit()
    return pd.DataFrame(rows, columns=COLUMNS["gaaraas"])


# ------------------------------------------------------------------
# Clean
# ------------------------------------------------------------------
def to_number(value):
    """'5 500 000 F CFA' -> 5500000 ; '180000 km' -> 180000 ; 'NA F CFA' -> None"""
    digits = re.sub(r"[^\d]", "", str(value))
    return int(digits) if digits else None


def clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for col in ("price", "mileage", "year"):
        df[col] = pd.to_numeric(df[col].apply(to_number), errors="coerce")
    df = df.drop_duplicates()
    # prix manquant ("NA") ou aberrant (ex : 2 milliards de FCFA) : on retire
    df = df.dropna(subset=["price"])
    df = df[(df["price"] >= 100_000) & (df["price"] <= 300_000_000)]
    # annee invalide -> valeur manquante (et non 0)
    df.loc[~df["year"].between(1960, 2026), "year"] = None
    for col in ("price", "mileage", "year"):
        df[col] = df[col].astype("Int64")
    return df


# ------------------------------------------------------------------
# PAGES
# ------------------------------------------------------------------
def page_scraper():
    st.header("Scraper des données (Selenium)")
    source = st.selectbox("Source", ["Dakar-Auto", "Gaaraas"])
    max_pages = 100
    n_pages = st.number_input("Nombre de pages", 1, max_pages, 2)

    if st.button("Lancer le scraping"):
        with st.spinner("Scraping en cours..."):
            if source == "Dakar-Auto":
                df, table = clean(scrape_dakar_auto(n_pages)), "dakar_auto"
            else:
                df, table = clean(scrape_gaaraas(n_pages)), "gaaraas"
        save_to_db(df, table)
        st.success(f"{len(df)} annonces nettoyées et enregistrées dans '{table}'.")
        st.dataframe(df)


def page_raw_data():
    st.header("Données brutes (Web Scraper)")
    files = {
        "Dakar-Auto (brut)": os.path.join(RAW_DIR, "dakar_auto_raw.csv"),
        "Gaaraas (brut)": os.path.join(RAW_DIR, "gaaraas_raw.csv"),
    }
    for label, path in files.items():
        if os.path.exists(path):
            with open(path, "rb") as f:
                st.download_button(f"Télécharger {label}", f, file_name=os.path.basename(path),
                                   mime="text/csv")
        else:
            st.warning(f"Fichier introuvable : {path}")


def page_dashboard():
    st.header("Dashboard (données nettoyées)")
    source = st.selectbox("Source", ["Dakar-Auto", "Gaaraas"])
    table = "dakar_auto" if source == "Dakar-Auto" else "gaaraas"
    df = load_from_db(table)

    if df.empty:
        st.info("Aucune donnée : lance d'abord un scraping.")
        return

    c1, c2, c3 = st.columns(3)
    c1.metric("Annonces", len(df))
    c2.metric("Prix moyen", f"{df['price'].mean():,.0f}")
    c3.metric("Année médiane", f"{df['year'].median():.0f}")

    st.subheader("Top 10 des marques")
    st.bar_chart(df["brand"].value_counts().head(10))

    st.subheader("Prix moyen par année")
    st.line_chart(df.groupby("year")["price"].mean())

    st.subheader("Données")
    st.dataframe(df)


def page_forms():
    st.header("Évaluation de l'application")
    st.link_button("Formulaire Kobo", KOBO_URL)
    st.link_button("Formulaire Google Forms", GFORM_URL)


# ------------------------------------------------------------------
# MAIN
# ------------------------------------------------------------------
st.set_page_config(page_title="Data Collection - Voitures Sénégal", layout="wide")
page = st.sidebar.radio("Menu", ["Scraper", "Données brutes", "Dashboard", "Évaluation"])

if page == "Scraper":
    page_scraper()
elif page == "Données brutes":
    page_raw_data()
elif page == "Dashboard":
    page_dashboard()
else:
    page_forms()
