
import streamlit as st
import pandas as pd
import requests
import sqlite3
import math
from datetime import datetime, timezone, date
from pathlib import Path

# ============================================================
# NEUROTRADE v8.0
# Ausschliesslich virtueller Handel - keine echten Börsenorders
# ============================================================

st.set_page_config(
    page_title="NeuroTrade AI",
    page_icon="📈",
    layout="wide"
)

DB_FILE = "neurotrade_v8.db"
API_URL = "https://api.twelvedata.com"
START_CAPITAL = 10000.0
RISK_PER_TRADE = 0.005
DAILY_LOSS_LIMIT = 50.0
MAX_TRADES_PER_DAY = 5
INTERVAL = "5min"
OUTPUT_SIZE = 120

# ------------------------------------------------------------
# Märkte und Instrumente
# Symbole können je nach Datenzugang unterschiedlich verfügbar
# sein. Nicht verfügbare Symbole werden als Fehler angezeigt.
# ------------------------------------------------------------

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

def db():
    return sqlite3.connect(DB_FILE, timeout=20)

def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                market TEXT NOT NULL,
                name TEXT NOT NULL,
                symbol TEXT NOT NULL,
                currency TEXT NOT NULL,
                quantity REAL NOT NULL,
                entry_price REAL NOT NULL,
                entry_fx REAL NOT NULL,
                stop_price REAL NOT NULL,
                target_price REAL NOT NULL,
                opened_at TEXT NOT NULL,
                exit_price REAL,
                exit_fx REAL,
                closed_at TEXT,
                pnl_eur REAL,
                status TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS processed_candles (
                symbol TEXT PRIMARY KEY,
                candle_time TEXT NOT NULL
            )
        """)
        con.commit()

def get_open_position():
    with db() as con:
        row = con.execute("""
            SELECT id, market, name, symbol, currency, quantity,
                   entry_price, entry_fx, stop_price, target_price,
                   opened_at
            FROM trades
            WHERE status='OPEN'
            ORDER BY id DESC LIMIT 1
        """).fetchone()
    return row

def get_history():
    with db() as con:
        return pd.read_sql_query(
            "SELECT * FROM trades ORDER BY id DESC LIMIT 100",
            con
        )

def get_daily_stats():
    today = date.today().isoformat()
    with db() as con:
        row = con.execute("""
            SELECT
                COUNT(*),
                COALESCE(SUM(CASE WHEN pnl_eur < 0 THEN pnl_eur ELSE 0 END), 0)
            FROM trades
            WHERE status='CLOSED' AND substr(closed_at, 1, 10)=?
        """, (today,)).fetchone()
        trades_today = con.execute("""
            SELECT COUNT(*) FROM trades
            WHERE substr(opened_at, 1, 10)=?
        """, (today,)).fetchone()[0]
    return int(trades_today), float(row[1])

def get_balance():
    with db() as con:
        pnl = con.execute("""
            SELECT COALESCE(SUM(pnl_eur), 0)
            FROM trades WHERE status='CLOSED'
        """).fetchone()[0]
    return START_CAPITAL + float(pnl)

# ------------------------------------------------------------
# Twelve Data API
# ------------------------------------------------------------

def get_api_key():
    try:
        return st.secrets["TWELVE_DATA_API_KEY"]
    except Exception:
        return ""

def api_request(endpoint, params):
    key = get_api_key()
    if not key:
        raise RuntimeError(
            "API-Schlüssel fehlt. Bitte in Streamlit unter "
            "Settings > Secrets TWELVE_DATA_API_KEY eintragen."
        )

    params = dict(params)
    params["apikey"] = key

    try:
        response = requests.get(
            f"{API_URL}/{endpoint}",
            params=params,
            timeout=20
        )
        response.raise_for_status()
        data = response.json()
    except requests.RequestException as exc:
        raise RuntimeError(f"Verbindung zu Twelve Data fehlgeschlagen: {exc}")

    if isinstance(data, dict) and data.get("status") == "error":
        raise RuntimeError(data.get("message", "Unbekannter API-Fehler"))

    if isinstance(data, dict) and "code" in data and "message" in data:
        raise RuntimeError(data["message"])

    return data

@st.cache_data(ttl=45, show_spinner=False)
def get_prices(symbol, interval=INTERVAL):
    data = api_request("time_series", {
        "symbol": symbol,
        "interval": interval,
        "outputsize": OUTPUT_SIZE,
        "timezone": "UTC",
        "format": "JSON"
    })

    values = data.get("values")
    if not values:
        raise RuntimeError(
            f"Keine Kursdaten für {symbol} erhalten. "
            "Symbol oder Datenzugang prüfen."
        )

    df = pd.DataFrame(values)
    required = ["datetime", "open", "high", "low", "close"]

    for col in required:
        if col not in df.columns:
            raise RuntimeError(f"API-Antwort enthält kein Feld: {col}")

    for col in ["open", "high", "low", "close", "volume"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    if "volume" not in df.columns:
        df["volume"] = 0.0

    df = df.dropna(subset=["close", "high", "low", "open"])
    df = df.sort_values("datetime").reset_index(drop=True)

    if len(df) < 30:
        raise RuntimeError("Zu wenige Kursdaten für eine zuverlässige Analyse.")

    return df

@st.cache_data(ttl=3600, show_spinner=False)
def get_eur_rate(currency):
    """Wert einer Einheit der Kurswährung in EUR."""
    currency = currency.upper()

    if currency == "EUR":
        return 1.0

    data = api_request("exchange_rate", {
        "symbol": f"{currency}/EUR",
        "format": "JSON"
    })

    rate = float(data.get("rate", 0))
    if rate <= 0:
        raise RuntimeError(
            f"Kein gültiger Wechselkurs für {currency}/EUR."
        )
    return rate

# ------------------------------------------------------------
# Technische Analyse
# ------------------------------------------------------------

def analyze(df, market):
    data = df.copy()

    data["ema9"] = data["close"].ewm(
        span=9, adjust=False
    ).mean()

    data["ema21"] = data["close"].ewm(
        span=21, adjust=False
    ).mean()

    delta = data["close"].diff()
    gains = delta.clip(lower=0)
    losses = -delta.clip(upper=0)

    avg_gain = gains.ewm(
        alpha=1/14, adjust=False, min_periods=14
    ).mean()

    avg_loss = losses.ewm(
        alpha=1/14, adjust=False, min_periods=14
    ).mean()

    rs = avg_gain / avg_loss.replace(0, float("nan"))
    data["rsi"] = 100 - (100 / (1 + rs))
    data["rsi"] = data["rsi"].fillna(50)

    previous_close = data["close"].shift(1)

    tr1 = data["high"] - data["low"]
    tr2 = (data["high"] - previous_close).abs()
    tr3 = (data["low"] - previous_close).abs()

    data["tr"] = pd.concat(
        [tr1, tr2, tr3], axis=1
    ).max(axis=1)

    data["atr"] = data["tr"].rolling(14).mean()

    # VWAP nur berechnen, wenn brauchbare Volumendaten existieren.
    volume = pd.to_numeric(data["volume"], errors="coerce").fillna(0)
    if volume.sum() > 0:
        typical = (
            data["high"] + data["low"] + data["close"]
        ) / 3
        data["vwap"] = (
            (typical * volume).cumsum() / volume.cumsum()
        )
    else:
        data["vwap"] = float("nan")

    latest = data.iloc[-1]
    previous = data.iloc[-2]

    # Marktübergreifende Strategie:
    # EMA-Trend + RSI-Bestätigung.
    # VWAP ist optional und blockiert Forex/Krypto nicht.
    trend_up = latest["ema9"] > latest["ema21"]
    trend_down = latest["ema9"] < latest["ema21"]

    buy = (
        trend_up
        and latest["rsi"] >= 50
        and latest["rsi"] <= 70
        and latest["close"] > latest["ema9"]
    )

    sell = (
        trend_down
        or latest["rsi"] >= 75
        or latest["rsi"] <= 30
    )

    if buy:
        signal = "KAUF"
    elif sell:
        signal = "VERKAUF"
    else:
        signal = "ABWARTEN"

    return data, signal

# ------------------------------------------------------------
# Virtueller Handel
# ------------------------------------------------------------

def already_processed(symbol, candle_time):
    with db() as con:
        row = con.execute("""
            SELECT candle_time FROM processed_candles
            WHERE symbol=?
        """, (symbol,)).fetchone()
    return row is not None and row[0] == candle_time

def mark_processed(symbol, candle_time):
    with db() as con:
        con.execute("""
            INSERT INTO processed_candles(symbol, candle_time)
            VALUES(?, ?)
            ON CONFLICT(symbol) DO UPDATE SET candle_time=excluded.candle_time
        """, (symbol, candle_time))
        con.commit()

def open_paper_trade(market, name, symbol, currency, price, atr):
    if get_open_position() is not None:
        return False, "Es ist bereits eine Position geöffnet."

    trades_today, daily_loss = get_daily_stats()

    if daily_loss <= -DAILY_LOSS_LIMIT:
        return False, "Tagesverlustlimit erreicht."

    if trades_today >= MAX_TRADES_PER_DAY:
        return False, "Maximale Anzahl an Trades heute erreicht."

    if not math.isfinite(atr) or atr <= 0:
        return False, "ATR ist nicht verfügbar."

    try:
        fx = get_eur_rate(currency)
    except Exception as exc:
        return False, f"EUR-Umrechnung nicht möglich: {exc}"

    stop = price - (1.5 * atr)
    risk_per_unit_eur = (price - stop) * fx

    if risk_per_unit_eur <= 0:
        return False, "Positionsgröße konnte nicht berechnet werden."

    balance = get_balance()
    risk_eur = balance * RISK_PER_TRADE
    quantity = risk_eur / risk_per_unit_eur

    if quantity <= 0 or not math.isfinite(quantity):
        return False, "Ungültige Positionsgröße."

    target = price + (2 * (price - stop))

    with db() as con:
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

    return True, "Virtuelle Position eröffnet."

def close_paper_trade(position, price, reason):
    trade_id = position[0]
    quantity = float(position[5])
    entry_price = float(position[6])
    entry_fx = float(position[7])
    currency = position[4]

    try:
        exit_fx = get_eur_rate(currency)
    except Exception:
        # Keine falsche Abrechnung bei fehlendem Wechselkurs.
        return False, "Schließen pausiert: EUR-Wechselkurs nicht verfügbar."

    pnl = (
        (price * exit_fx) - (entry_price * entry_fx)
    ) * quantity

    with db() as con:
        con.execute("""
            UPDATE trades
            SET exit_price=?, exit_fx=?, closed_at=?,
                pnl_eur=?, status='CLOSED'
            WHERE id=? AND status='OPEN'
        """, (
            price,
            exit_fx,
            datetime.now(timezone.utc).isoformat(),
            pnl,
            trade_id
        ))
        con.commit()

    return True, f"{reason}. Ergebnis: {pnl:+.2f} €"

def process_candle(market, name, symbol, currency, df, signal, auto_trade):
    latest = df.iloc[-1]
    candle_time = str(latest["datetime"])
    price = float(latest["close"])
    high = float(latest["high"])
    low = float(latest["low"])
    atr = float(latest["atr"])

    position = get_open_position()

    # Nur eine Verarbeitung je neuer Kerze.
    if already_processed(symbol, candle_time):
        return "Diese Kerze wurde bereits verarbeitet."

    message = "Neue Kerze verarbeitet."

    if position is not None:
        pos_symbol = position[3]

        if pos_symbol == symbol:
            stop = float(position[8])
            target = float(position[9])

            # Konservativ: Falls Stop und Ziel in derselben Kerze
            # berührt wurden, wird der Stop zuerst angenommen.
            if low <= stop:
                ok, message = close_paper_trade(
                    position, stop, "Stop-Loss ausgelöst"
                )
            elif high >= target:
                ok, message = close_paper_trade(
                    position, target, "Kursziel erreicht"
                )
            elif signal == "VERKAUF" and auto_trade:
                ok, message = close_paper_trade(
                    position, price, "Verkaufssignal"
                )
            else:
                message = "Position wird weiter überwacht."
        else:
            message = (
                f"Position in {pos_symbol} ist noch offen. "
                "Es wird kein weiterer Trade eröffnet."
            )

    elif auto_trade and signal == "KAUF":
        ok, message = open_paper_trade(
            market, name, symbol, currency, price, atr
        )

    mark_processed(symbol, candle_time)
    return message

# ------------------------------------------------------------
# Dashboard
# ------------------------------------------------------------

init_db()

st.title("📈 NeuroTrade AI")
st.caption(
    "Version 8.0 | Automatisierter virtueller Handel | "
    "Keine echten Börsenorders"
)

if not get_api_key():
    st.error(
        "API-Schlüssel fehlt. Öffne in Streamlit "
        "Manage app > Settings > Secrets und prüfe "
        "TWELVE_DATA_API_KEY."
    )
    st.stop()

# Auswahl
col1, col2, col3 = st.columns(3)

with col1:
    market = st.selectbox("Markt", list(MARKETS.keys()))

with col2:
    instrument_names = list(MARKETS[market].keys())
    name = st.selectbox("Instrument", instrument_names)

with col3:
    interval_choice = st.selectbox(
        "Zeitrahmen",
        ["5min", "15min", "30min", "1h"],
        index=0
    )

symbol, currency = MARKETS[market][name]

st.divider()

# Risiko und Kontostand
balance = get_balance()
trades_today, daily_loss = get_daily_stats()
position = get_open_position()

a, b, c, d = st.columns(4)
a.metric("Virtuelles Kapital", f"{balance:,.2f} €")
b.metric("Trades heute", f"{trades_today}/{MAX_TRADES_PER_DAY}")
c.metric("Tagesverlust", f"{daily_loss:,.2f} €")
d.metric("Risikolimit pro Trade", "0,5 %")

st.caption(
    f"Tagesverlustgrenze: {DAILY_LOSS_LIMIT:.2f} € | "
    f"Startkapital: {START_CAPITAL:,.2f} €"
)

# Automatik
auto_trade = st.toggle(
    "Automatischen virtuellen Handel aktivieren",
    value=False,
    help="Bei neuen Kerzen werden Signale automatisch verarbeitet. "
         "Es werden niemals echte Börsenorders gesendet."
)

st.warning(
    "Die Automatik arbeitet nur, solange die Streamlit-App aktiv ist. "
    "Kostenloses Hosting garantiert keinen durchgehenden 24/7-Betrieb."
)

# ------------------------------------------------------------
# Live-Analyse: Aktualisierung alle 60 Sekunden
# ------------------------------------------------------------

@st.fragment(run_every="60s")
def live_dashboard():
    st.subheader(f"{name} · {symbol}")

    try:
        df = get_prices(symbol, interval_choice)
        analyzed, signal = analyze(df, market)
        latest = analyzed.iloc[-1]

        price = float(latest["close"])
        ema9 = float(latest["ema9"])
        ema21 = float(latest["ema21"])
        rsi = float(latest["rsi"])
        atr = float(latest["atr"]) if pd.notna(latest["atr"]) else 0.0
        vwap = latest["vwap"]

        x1, x2, x3, x4 = st.columns(4)
        x1.metric("Letzter Kurs", f"{price:,.5f} {currency}")
        x2.metric("EMA 9", f"{ema9:,.5f}")
        x3.metric("EMA 21", f"{ema21:,.5f}")
        x4.metric("RSI 14", f"{rsi:.1f}")

        if signal == "KAUF":
            st.success("🟢 Signal: KAUF")
        elif signal == "VERKAUF":
            st.error("🔴 Signal: VERKAUF")
        else:
            st.info("🟡 Signal: ABWARTEN")

        if pd.notna(vwap):
            st.write(f"VWAP: {float(vwap):,.5f}")
        else:
            st.write("VWAP: Keine brauchbaren Volumendaten verfügbar.")

        st.write(
            f"Letzte Kerze (UTC): {latest['datetime']} | "
            f"ATR: {atr:.6f}"
        )

        # Position und automatischer Handel
        result = process_candle(
            market, name, symbol, currency,
            analyzed, signal, auto_trade
        )
        st.caption(result)

        current_position = get_open_position()

        if current_position:
            st.subheader("Offene virtuelle Position")
            st.write(f"Instrument: {current_position[2]}")
            st.write(f"Symbol: {current_position[3]}")
            st.write(f"Menge: {current_position[5]:.6f}")
            st.write(f"Einstieg: {current_position[6]:.6f}")
            st.write(f"Stop-Loss: {current_position[8]:.6f}")
            st.write(f"Kursziel: {current_position[9]:.6f}")

            if current_position[3] == symbol:
                try:
                    fx = get_eur_rate(currency)
                    unrealized = (
                        (price * fx)
                        - (current_position[6] * current_position[7])
                    ) * current_position[5]
                    st.metric(
                        "Unrealisierter Gewinn/Verlust",
                        f"{unrealized:+.2f} €"
                    )
                except Exception:
                    st.caption("Aktueller EUR-Wechselkurs nicht verfügbar.")

        st.subheader("Kursverlauf")
        chart = analyzed.set_index("datetime")[
            ["close", "ema9", "ema21"]
        ]
        st.line_chart(chart)

        with st.expander("Letzte Kursdaten"):
            st.dataframe(
                analyzed.tail(15)[
                    ["datetime", "open", "high", "low",
                     "close", "ema9", "ema21", "rsi"]
                ].sort_values("datetime", ascending=False),
                use_container_width=True
            )

    except Exception as exc:
        st.error(f"Analyse nicht möglich: {exc}")
        st.info(
            "Prüfe das Symbol, den Twelve-Data-Zugang und "
            "dein API-Limit. Nicht jedes Instrument ist in jedem "
            "kostenlosen Datenpaket verfügbar."
        )

live_dashboard()

# ------------------------------------------------------------
# Handelshistorie
# ------------------------------------------------------------

st.divider()
st.subheader("📚 Handelshistorie")

history = get_history()

if history.empty:
    st.info("Noch keine virtuellen Trades vorhanden.")
else:
    visible = history[
        [
            "market", "name", "symbol", "quantity",
            "entry_price", "exit_price", "pnl_eur",
            "status", "opened_at", "closed_at"
        ]
    ].copy()

    st.dataframe(visible, use_container_width=True)

    closed = history[history["status"] == "CLOSED"]
    if not closed.empty:
        wins = int((closed["pnl_eur"] > 0).sum())
        losses = int((closed["pnl_eur"] <= 0).sum())
        winrate = wins / len(closed) * 100

        h1, h2, h3 = st.columns(3)
        h1.metric("Geschlossene Trades", len(closed))
        h2.metric("Gewinnquote", f"{winrate:.1f} %")
        h3.metric("Verlust-Trades", losses)

# ------------------------------------------------------------
# Sicherheitshinweise
# ------------------------------------------------------------

st.divider()
st.caption(
    "NeuroTrade v8.0 ist eine experimentelle Paper-Trading-Anwendung. "
    "Die Signale sind keine Gewinn- oder Verlustgarantie. "
    "Kurse können verzögert, unvollständig oder nicht verfügbar sein. "
    "Die App führt ausschließlich virtuelle Transaktionen aus."
)
