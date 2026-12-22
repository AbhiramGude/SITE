<<<<<<< HEAD
# SITE

site scope analysis
=======
# SiteScope v2 — Step 1: Base Website

Lightweight, modular foundation for locating any site pin in India, resolving full place details via OpenStreetMap Nominatim, and recording base plot requirements with explicit metadata tagging.

## Repository Structure

```text
site_scope_v2/
├── app.py                  # Streamlit entrypoint (theme-adaptive Light/Dark UI)
├── requirements.txt        # Python 3.12–compatible dependencies
├── .gitignore
├── .streamlit/
│   └── config.toml         # Minimal client toolbar, no hardcoded light-only theme
├── README.md
├── schemas/
│   ├── __init__.py
│   ├── metadata.py         # Standard TrackedParam metadata wrapper
│   └── parcel.py           # PlaceDetails, BaseSiteProfile, SiteWorkspaceState
├── engine/
│   ├── __init__.py
│   └── validation.py       # 100% pure-Python validators and unit converters
├── services/
│   ├── __init__.py
│   └── geocoding.py        # Nominatim forward search & reverse geocoding
└── tests/
    ├── test_base_schema.py # Metadata, validation, and engine AST purity tests
    └── test_geocoding.py   # Mocked Nominatim tests
```

## Architecture Notes

- `engine/` is strictly pure Python (zero `streamlit`, `requests`, or HTTP imports), enforced by an AST test in `tests/test_base_schema.py`.
- All HTTP calls live in `services/`.
- No hardcoded demo-city bias, no fake scores, and no silent plot-area defaults.

## Local Setup & Run

```powershell
cd site_scope_v2
py -3.12 -m venv .venv   # or py -3.11
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
pytest -v
streamlit run app.py
```

## Deploy to Streamlit Community Cloud

1. Push `site_scope_v2/` to a GitHub repository (with `app.py` and `requirements.txt` at the repo root):
   ```powershell
   git init
   git add .
   git commit -m "Step 1: Base website with map and geocoding"
   git branch -M main
   git remote add origin https://github.com/<your-username>/site-scope-v2.git
   git push -u origin main
   ```
2. Open [share.streamlit.io](https://share.streamlit.io/), sign in with GitHub, and click **Create app**.
3. Choose your repository, branch (`main`), and main file path (`app.py`).
4. Under **Advanced settings**, select **Python 3.12**.
5. Click **Deploy**.
>>>>>>> 78902c6 (Step 1: Base website with map and geocoding)
