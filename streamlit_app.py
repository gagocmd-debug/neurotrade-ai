
import streamlit as st
import pandas as pd
import requests
import sqlite3
import math
from datetime import datetime, timezone, date

st.set_page_config(
    page_title="NeuroTrade AI",
    page_icon="📈",
    layout="wide"
)

DB_FILE = "neurotrade_v9.db"
API_URL = "https://api.twelvedata.com"
START_CAPITAL = 10000.0
RISK_PER_TRADE = 0.005
DAILY_LOSS_LIMIT = 50.0
MAX_TRADES_PER_DAY = 5
SCAN_SECONDS = 150
INTERVAL = "5min"

MARKETS = {
    "Aktien": {
        "Apple": ("AAPL", "USD"),
        "Microsoft": ("MSFT", "USD"),
        "Nvidia": ("NVDA", "USD"),
        "Amazon": ("AMZN", "USD"),
        "Alphabet": ("GOOGL", "USD"),
        "Tesla": ("TSLA", "USD"),
        "SAP": ("SAP:XETR", "EUR"),
        "Siemens": ("SIE:XETR", "EUR"),
        "Allianz": ("ALV:XETR", "EUR"),
        "Deutsche Telekom": ("DTE:XETR", "EUR"),
    },
    "Forex": {
        "EUR/USD": ("EUR/USD", "USD"),
        "GBP/USD": ("GBP/USD", "USD"),
        "USD/JPY": ("USD/JPY", "JPY"),
        "USD/CHF": ("USD/CHF", "CHF"),
        "AUD/USD": ("AUD/USD", "USD"),
        "EUR/GBP": ("EUR/GBP", "GBP"),
        "EUR/JPY": ("EUR/JPY", "JPY"),
    },
    "Krypto": {
        "Bitcoin": ("BTC/USD", "USD"),
        "Ethereum": ("ETH/USD", "USD"),
        "XRP": ("XRP/USD", "USD"),
        "Solana": ("SOL/USD", "USD"),
        "Litecoin": ("LTC/USD", "USD"),
    },
    "Indizes": {
        "S&P 500": ("SPX", "USD"),
        "NASDAQ 100": ("NDX", "USD"),
        "DAX": ("DAX", "EUR"),
    },
    "Rohstoffe": {
        "Gold": ("XAU/USD", "USD"),
        "Silber": ("XAG/USD", "USD"),
        "WTI Öl": ("WTI/USD", "USD"),
    },
    "ETFs": {
        "SPDR S&P 500 ETF": ("SPY", "USD"),
        "Invesco QQQ": ("QQQ", "USD"),
        "iShares Core MSCI World": ("IWDA", "EUR"),
    }
}

# ------------------------------------------------------------
# Datenbank
# ------------------------------------------------------------

def connect_db():
    return sqlite3.connect(DB_FILE, timeout=20)

def init_db():
    with connect_db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                market TEXT,
                name TEXT,
                symbol TEXT,
                currency TEXT,
                quantity REAL,
                entry_price REAL,
                entry_fx REAL,
                stop_price REAL,
                target_price REAL,
                opened_at TEXT,
                exit_price REAL,
                exit_fx REAL,
                closed_at TEXT,
                pnl_eur REAL,
                status TEXT
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS scan_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                checked_at TEXT,
                market TEXT,
                name TEXT,
                symbol TEXT,
                price REAL,
                signal TEXT,
                message TEXT
            )
        """)
        con.commit()

def open_position():
    with connect_db() as con:
        return con.execute("""
            SELECT id, market, name, symbol, currency, quantity,
                   entry_price, entry_fx, stop_price, target_price,
                   opened_at
            FROM trades
            WHERE status='OPEN'
            ORDER BY id DESC LIMIT 1
        """).fetchone()

def history():
    with connect_db() as con:
        return pd.read_sql_query(
            "SELECT * FROM trades ORDER BY id DESC LIMIT 200",
            con
        )

def log_scan(market, name, symbol, price, signal, message):
    with connect_db() as con:
        con.execute("""
            INSERT INTO scan_log
            (checked_at, market, name, symbol, price, signal, message)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            datetime.now(timezone.utc).isoformat(),
            market, name, symbol, price, signal, message
        ))
        con.commit()

def daily_stats():
    today = date.today().isoformat()
    with connect_db() as con:
        count = con.execute("""
            SELECT COUNT(*) FROM trades
            WHERE substr(opened_at,1,10)=?
        """, (today,)).fetchone()[0]

        loss = con.execute("""
            SELECT COALESCE(SUM(pnl_eur),0) FROM trades
            WHERE status='CLOSED'
            AND substr(closed_at,1,10)=?
            AND pnl_eur < 0
        """, (today,)).fetchone()[0]

        return int(count), float(loss)

def balance():
    with connect_db() as con:
        pnl = con.execute("""
            SELECT COALESCE(SUM(pnl_eur),0)
            FROM trades WHERE status='CLOSED'
        """).fetchone()[0]
    return START_CAPITAL + float(pnl)

# ------------------------------------------------------------
# API
# ------------------------------------------------------------

def api_key():
    try:
        return st.secrets["TWELVE_DATA_API_KEY"]
    except Exception:
        return ""

def api_call(endpoint, params):
    key = api_key()
    if not key:
        raise RuntimeError("TWELVE_DATA_API_KEY fehlt in Streamlit Secrets.")

    p = dict(params)
    p["apikey"] = key

    try:
        response = requests.get(
            f"{API_URL}/{endpoint}",
            params=p,
            timeout=20
        )
        response.raise_for_status()
        data = response.json()
    except requests.RequestException as exc:
        raise RuntimeError(f"API-Verbindungsfehler: {exc}")

    if isinstance(data, dict) and (
        data.get("status") == "error" or
        ("code" in data and "message" in data)
    ):
        raise RuntimeError(data.get("message", "API-Fehler"))

    return data

@st.cache_data(ttl=90, show_spinner=False)
def fetch_prices(symbol):
    data = api_call("time_series", {
        "symbol": symbol,
        "interval": INTERVAL,
        "outputsize": 100,
        "timezone": "UTC",
        "format": "JSON"
    })

    if not data.get("values"):
        raise RuntimeError(f"Keine Kursdaten für {symbol}.")

    df = pd.DataFrame(data["values"])

    for col in ["open", "high", "low", "close"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    if "volume" in df.columns:
        df["volume"] = pd.to_numeric(
            df["volume"], errors="coerce"
        ).fillna(0)
    else:
        df["volume"] = 0.0

    df = df.dropna(
        subset=["open", "high", "low", "close"]
    )
    df = df.sort_values("datetime").reset_index(drop=True)

    if len(df) < 30:
        raise RuntimeError("Zu wenige Kursdaten.")

    return df

@st.cache_data(ttl=3600, show_spinner=False)
def eur_rate(currency):
    if currency == "EUR":
        return 1.0

    data = api_call("exchange_rate", {
        "symbol": f"{currency}/EUR",
        "format": "JSON"
    })

    rate = float(data.get("rate", 0))
    if rate <= 0:
        raise RuntimeError(f"Wechselkurs {currency}/EUR nicht verfügbar.")
    return rate

# ------------------------------------------------------------
# Analyse
# ------------------------------------------------------------

def analyze(df):
    d = df.copy()

    d["ema9"] = d["close"].ewm(
        span=9, adjust=False
    ).mean()

    d["ema21"] = d["close"].ewm(
        span=21, adjust=False
    ).mean()

    delta = d["close"].diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.ewm(
        alpha=1/14, adjust=False, min_periods=14
    ).mean()
    avg_loss = loss.ewm(
        alpha=1/14, adjust=False, min_periods=14
    ).mean()

    rs = avg_gain / avg_loss.replace(0, float("nan"))
    d["rsi"] = (100 - 100 / (1 + rs)).fillna(50)

    previous = d["close"].shift(1)
    tr = pd.concat([
        d["high"] - d["low"],
        (d["high"] - previous).abs(),
        (d["low"] - previous).abs()
    ], axis=1).max(axis=1)

    d["atr"] = tr.rolling(14).mean()

    last = d.iloc[-1]

    # VWAP ist optional, weil viele Forex-Daten
    # kein brauchbares Börsenvolumen enthalten.
    if d["volume"].sum() > 0:
        typical = (d["high"] + d["low"] + d["close"]) / 3
        d["vwap"] = (
            (typical * d["volume"]).cumsum()
            / d["volume"].cumsum()
        )
    else:
        d["vwap"] = float("nan")

    buy = (
        last["ema9"] > last["ema21"]
        and last["close"] > last["ema9"]
        and 50 <= last["rsi"] <= 70
    )

    sell = (
        last["ema9"] < last["ema21"]
        or last["rsi"] >= 75
        or last["rsi"] <= 30
    )

    if buy:
        signal = "KAUF"
    elif sell:
        signal = "VERKAUF"
    else:
        signal = "ABWARTEN"

    return d, signal

# ------------------------------------------------------------
# Virtuelle Trades
# ------------------------------------------------------------

def open_trade(market, name, symbol, currency, price, atr):
    position = open_position()
    if position:
        return False, "Es ist bereits eine Position offen."

    count, loss = daily_stats()

    if loss <= -DAILY_LOSS_LIMIT:
        return False, "Tagesverlustlimit erreicht."

    if count >= MAX_TRADES_PER_DAY:
        return False, "Maximal 5 Trades heute erreicht."

    if not math.isfinite(atr) or atr <= 0:
        return False, "ATR nicht verfügbar."

    fx = eur_rate(currency)
    stop = price - 1.5 * atr
    risk_per_unit = (price - stop) * fx

    if risk_per_unit <= 0:
        return False, "Positionsgröße nicht berechenbar."

    quantity = balance() * RISK_PER_TRADE / risk_per_unit
    target = price + 2 * (price - stop)

    if not math.isfinite(quantity) or quantity <= 0:
        return False, "Ungültige Positionsgröße."

    with connect_db() as con:
        con.execute("""
            INSERT INTO trades (
                market, name, symbol, currency, quantity,
                entry_price, entry_fx, stop_price, target_price,
                opened_at, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN')
        """, (
            market, name, symbol, currency, quantity,
            price, fx, stop, target,
            datetime.now(timezone.utc).isoformat()
        ))
        con.commit()

    return True, "Virtueller Kauf ausgeführt."

def close_trade(pos, price, reason):
    fx = eur_rate(pos[4])
    pnl = (
        price * fx - float(pos[6]) * float(pos[7])
    ) * float(pos[5])

    with connect_db() as con:
        con.execute("""
            UPDATE trades
            SET exit_price=?, exit_fx=?, closed_at=?,
                pnl_eur=?, status='CLOSED'
            WHERE id=? AND status='OPEN'
        """, (
            price, fx,
            datetime.now(timezone.utc).isoformat(),
            pnl, pos[0]
        ))
        con.commit()

    return f"{reason}: {pnl:+.2f} €"

def handle_instrument(market, name, symbol, currency, df, signal):
    last = df.iloc[-1]
    price = float(last["close"])
    high = float(last["high"])
    low = float(last["low"])
    atr = float(last["atr"]) if pd.notna(last["atr"]) else 0.0

    pos = open_position()

    if pos:
        if pos[3] != symbol:
            return "Andere Position offen; neue Käufe pausieren."

        if low <= float(pos[8]):
            return close_trade(pos, float(pos[8]), "Stop-Loss")
        if high >= float(pos[9]):
            return close_trade(pos, float(pos[9]), "Kursziel")
        if signal == "VERKAUF":
            return close_trade(pos, price, "Verkaufssignal")

        return "Offene Position wird überwacht."

    if signal == "KAUF":
        ok, message = open_trade(
            market, name, symbol, currency, price, atr
        )
        return message

    return "Kein Kaufsignal – warte auf nächste Prüfung."

# ------------------------------------------------------------
# Scanner
# ------------------------------------------------------------

ALL_INSTRUMENTS = []
for market_name, instruments in MARKETS.items():
    for instrument_name, details in instruments.items():
        ALL_INSTRUMENTS.append((
            market_name, instrument_name, details[0], details[1]
        ))

init_db()

if "scan_index" not in st.session_state:
    st.session_state.scan_index = 0

if "auto_enabled" not in st.session_state:
    st.session_state.auto_enabled = True

st.title("📈 NeuroTrade AI")
st.caption("Version 9.0 · Automatischer Multi-Markt-Paper-Trader")

if not api_key():
    st.error("API-Schlüssel fehlt in Streamlit Secrets.")
    st.stop()

# Automatik standardmäßig eingeschaltet
st.session_state.auto_enabled = st.toggle(
    "Automatischen virtuellen Handel aktivieren",
    value=st.session_state.auto_enabled
)

st.warning(
    "Nur virtuelles Trading. Die App muss geöffnet und aktiv sein. "
    "Kostenloses Hosting garantiert keinen 24/7-Betrieb."
)

count, daily_loss = daily_stats()
pos = open_position()

c1, c2, c3, c4 = st.columns(4)
c1.metric("Virtuelles Kapital", f"{balance():,.2f} €")
c2.metric("Trades heute", f"{count}/5")
c3.metric("Tagesverlust", f"{daily_loss:.2f} €")
c4.metric("Instrumente im Scanner", len(ALL_INSTRUMENTS))

# Statusbereich
status_area = st.container()

@st.fragment(run_every=f"{SCAN_SECONDS}s")
def automatic_scanner():
    if not st.session_state.auto_enabled:
        st.info("Automatik ausgeschaltet.")
        return

    # Offene Position zuerst überwachen.
    pos = open_position()

    if pos:
        selected = next(
            (
                item for item in ALL_INSTRUMENTS
                if item[2] == pos[3]
            ),
            None
        )
        if selected is None:
            st.error("Offene Position ist nicht in der Instrumentenliste.")
            return
    else:
        selected = ALL_INSTRUMENTS[
            st.session_state.scan_index % len(ALL_INSTRUMENTS)
        ]
        st.session_state.scan_index = (
            st.session_state.scan_index + 1
        ) % len(ALL_INSTRUMENTS)

    market, name, symbol, currency = selected

    st.subheader("Automatischer Markt-Scanner")
    st.write(f"**Prüfe gerade:** {market} · {name} ({symbol})")

    try:
        df = fetch_prices(symbol)
        analyzed, signal = analyze(df)

        latest = analyzed.iloc[-1]
        price = float(latest["close"])

        message = handle_instrument(
            market, name, symbol, currency,
            analyzed, signal
        )

        log_scan(
            market, name, symbol, price, signal, message
        )

        if signal == "KAUF":
            st.success(f"🟢 Kaufsignal: {name}")
        elif signal == "VERKAUF":
            st.error(f"🔴 Verkaufssignal: {name}")
        else:
            st.info(f"🟡 {name}: Abwarten")

        st.write(message)
        st.write(f"Letzter Kurs: {price:.6f} {currency}")
        st.write(f"RSI: {latest['rsi']:.1f}")
        st.write(f"EMA 9: {latest['ema9']:.6f}")
        st.write(f"EMA 21: {latest['ema21']:.6f}")

        if pd.notna(latest["vwap"]):
            st.write(f"VWAP: {latest['vwap']:.6f}")
        else:
            st.write("VWAP: nicht verfügbar – wird nicht vorausgesetzt.")

        st.caption(
            f"Letzte Kerze (UTC): {latest['datetime']} | "
            f"Nächste Prüfung in ca. {SCAN_SECONDS} Sekunden."
        )

    except Exception as exc:
        log_scan(
            market, name, symbol, None,
            "FEHLER", str(exc)
        )
        st.error(f"{symbol}: {exc}")
        st.caption("Der Scanner fährt beim nächsten Durchlauf fort.")

    pos = open_position()
    if pos:
        st.subheader("Offene virtuelle Position")
        st.write(f"Instrument: {pos[2]} ({pos[3]})")
        st.write(f"Einstieg: {pos[6]:.6f}")
        st.write(f"Menge: {pos[5]:.6f}")
        st.write(f"Stop-Loss: {pos[8]:.6f}")
        st.write(f"Kursziel: {pos[9]:.6f}")
    else:
        st.write("Aktuell keine offene Position.")

automatic_scanner()

# ------------------------------------------------------------
# Scanner-Protokoll
# ------------------------------------------------------------

st.divider()
st.subheader("Letzte Scanner-Aktivitäten")

with connect_db() as con:
    logs = pd.read_sql_query("""
        SELECT checked_at, market, name, symbol,
               price, signal, message
        FROM scan_log
        ORDER BY id DESC LIMIT 30
    """, con)

if logs.empty:
    st.info("Noch keine Scanner-Aktivitäten.")
else:
    st.dataframe(logs, use_container_width=True)

# ------------------------------------------------------------
# Handelshistorie
# ------------------------------------------------------------

st.divider()
st.subheader("Virtuelle Handelshistorie")

trades = history()

if trades.empty:
    st.info("Noch keine Trades.")
else:
    st.dataframe(
        trades[[
            "market", "name", "symbol", "quantity",
            "entry_price", "exit_price", "pnl_eur",
            "status", "opened_at", "closed_at"
        ]],
        use_container_width=True
    )

st.caption(
    "NeuroTrade v9.0 · Paper Trading · Keine echten Börsenorders. "
    "Kursdaten, Symbole und API-Verfügbarkeit hängen vom Datenanbieter ab."
)
