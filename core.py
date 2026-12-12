import copy
import csv
import datetime
import hashlib
import json
import math
import os
import random
import threading
import tempfile
import time
import shim as tk
from shim import messagebox
import numpy as np

# Opsiyonel otomatik veri ve fikstür çekme için nba_api kontrolü
try:
    from nba_api.stats.endpoints import leaguedashteamstats, scoreboardv2, teamgamelog
    NBA_API_AVAILABLE = True
except ImportError:
    NBA_API_AVAILABLE = False

DATA_FILE = "nba_bets_data.json"
# Stats cache is stored in a user-writable folder instead of the app's working
# directory (which may be read-only, shared, or protected by Windows permissions).
APP_CACHE_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "NBA Monte Carlo Pro")
STATS_CACHE_FILE = os.path.join(APP_CACHE_DIR, "nba_stats_cache.json")
LEGACY_STATS_CACHE_FILE = "nba_stats_cache.json"
SLATE_CACHE_FILE = os.path.join(APP_CACHE_DIR, "nba_slate_cache.json")

# --- MODEL AYARLARI (v7.5) ---
DEFAULT_TOTAL_SD = 18.0        # Maç toplamı standart sapması (puan). Gerçek NBA'de genelde ~17-19
MIN_TOTAL_SD = 15.0
MAX_TOTAL_SD = 22.0
DEFAULT_SHRINK_K = 0.35        # 1.0 = sadece model, 0.0 = sadece piyasa ana toplamı
AUTO_BRAKE_GAP = 7.0           # Ham model - piyasa farkı bu eşiği aşarsa shrink_k frenlenir
AUTO_BRAKE_MAX_K = 0.20        # Şüphe freni devreye girdiğinde izin verilen maksimum k
EXTRA_EDGE_W = 0.20            # Zero-sum kalibre eşleşme düzeltmesi ağırlığı (çift sayımı önler)
NOVIG_BLEND_W = 0.25           # opp_odds girildiğinde logit uzayında no-vig piyasa ağırlığı
MIN_EDGE_PCT = 3.0             # sinyal için gereken minimum edge (%)
MAX_MODEL_MARKET_GAP = 12.0    # model-piyasa olasılık farkı uyarı eşiği (yüzde puan)
EMPIRICAL_MIN_N = 30           # deneysel kuyruk için gereken minimum sonuçlu bahis
MARGIN_SD_TARGET = 12.5        # maç farkı (margin) standart sapması hedefi (HOME ML için)
LADDER_LINES = [x + 0.5 for x in range(185, 262)]   # 185.5 ... 261.5
LADDER_ARR = np.array(LADDER_LINES)
ENSEMBLE_WEIGHTS = {"split_season": 0.4, "split_l10": 0.3, "overall": 0.3}
GAME_LOG_FILE = "nba_game_log.json"   # Slate'teki TÜM maçların günlük logu (seçilmemiş örneklem)
QUARTER_FILE = "nba_quarter_history.json"   # Geçmiş maçların çeyrek toplamları (ev+dep)
QUARTER_THRESHOLD = 55         # "Çeyrek toplamı bu değer ve üstü" eşiği (ana ekrandan değiştirilebilir)
QUARTER_MIN_GAMES = 200        # Çeyrek modeli için gereken minimum geçmiş maç sayısı
QUARTER_BACKFILL_DAYS = 420    # Çeyrek geçmişi çekilirken geriye bakılacak gün (geçen sezon + bu sezon)
QUARTER_SKIP_P_DEFAULT = 90.0   # "En az 1 çeyrek 55+" olasılığı bunun altındaysa KAÇIN (başlangıç değeri; log analizine göre ayarla)
QUARTER_COND_HALFWIDTH = 60     # Çeyrek sapması, benzer toplamlı en yakın ~2x60 geçmiş maçtan çekilir
ERROR_SHAPE_MIN = 150           # Toplam hata şeklini (çarpıklık/kuyruk) log'dan almak için gereken sonuçlu maç
RESULTS_DIR = os.path.join(APP_CACHE_DIR, "results")   # Kullanıcı AppData altında yazılabilir arşiv klasörü
ARCHIVE_NAME = "nba_mac_arsivi.json"          # Maç logunun kalıcı kopyası (hiçbir kayıt silinmez)
ARCHIVE_FILE = ARCHIVE_NAME                   # ESKİ konum (botun klasörü): sadece ilk geçişte okunur
STYLE_AGG_TOP_N = 10            # Hücum ratingi ilk N + (tempo veya 3P oranı ilk N) => "AGRESİF HÜCUM"
STYLE_TOP_N = 8                 # Oyun stili etiketleri için ilk/son N eşiği
RISK_DEF_TOP_N = 8             # Her iki takım da savunmada ilk N ise bayrak
RISK_3P_HEAT = 3.0             # L10 3P% - sezon 3P% (yüzde puan) bu değeri aşarsa "sıcak" bayrağı
DROUGHT_DROP = 15.0            # Gerçek toplam piyasanın bu kadar altındaysa "kuraklık" sayılır
PACE_SLOPE = 2.9               # v7.5: tempo düzeltmesi eğimi (puan / tempo birimi). 0 = kapalı. Kaynak: 3 sezon backtest (b = +2.95, 95% aralık 2.38-3.52)
PACE_ADJ_CAP = 6.0             # Tempo düzeltmesinin tavanı (puan, +/-) - uç değerlerde aşırı ekstrapolasyonu önler
SLOW_PAIR_NOTE = ("Backtest (3 sezon, 3212 maç, sade model): bu maçlarda gerçek toplam modelden ort. 3.7 puan düşük geldi; "
                  "15+ puan düşük kalma oranı %26.6 (diğer maçlarda %18.5).")

# --- VARSAYILAN VERİTABANI: GENEL (OVERALL / L10) ---
DEFAULT_OVERALL_STATS = {
    "Boston Celtics": {"off": 117.9, "def": 103.7, "pace": 96.64, "efg": 54.8, "ts": 58.7, "tov": 15.5, "oreb": 34.3, "fg3_rate": 0.44, "fg3_pct": 37.5, "opp_fg3_pct": 35.0},
    "Minnesota Timberwolves": {"off": 116.7, "def": 105.3, "pace": 98.98, "efg": 55.1, "ts": 57.5, "tov": 16.0, "oreb": 34.9, "fg3_rate": 0.41, "fg3_pct": 36.8, "opp_fg3_pct": 35.2},
    "Detroit Pistons": {"off": 113.5, "def": 106.3, "pace": 99.18, "efg": 54.6, "ts": 58.1, "tov": 13.0, "oreb": 28.0, "fg3_rate": 0.37, "fg3_pct": 35.8, "opp_fg3_pct": 35.5},
    "San Antonio Spurs": {"off": 121.7, "def": 106.8, "pace": 98.98, "efg": 54.2, "ts": 58.4, "tov": 12.0, "oreb": 35.2, "fg3_rate": 0.39, "fg3_pct": 36.2, "opp_fg3_pct": 35.4},
    "Houston Rockets": {"off": 117.4, "def": 108.8, "pace": 97.58, "efg": 54.5, "ts": 58.5, "tov": 15.0, "oreb": 35.7, "fg3_rate": 0.38, "fg3_pct": 36.0, "opp_fg3_pct": 35.6},
    "Golden State Warriors": {"off": 121.1, "def": 109.5, "pace": 99.48, "efg": 58.5, "ts": 62.4, "tov": 15.0, "oreb": 32.8, "fg3_rate": 0.45, "fg3_pct": 38.2, "opp_fg3_pct": 35.8},
    "New York Knicks": {"off": 117.7, "def": 109.6, "pace": 94.40, "efg": 52.9, "ts": 56.8, "tov": 14.0, "oreb": 38.7, "fg3_rate": 0.38, "fg3_pct": 36.5, "opp_fg3_pct": 35.7},
    "Dallas Mavericks": {"off": 111.8, "def": 110.5, "pace": 97.96, "efg": 54.5, "ts": 58.3, "tov": 16.0, "oreb": 33.9, "fg3_rate": 0.40, "fg3_pct": 36.4, "opp_fg3_pct": 36.0},
    "Oklahoma City Thunder": {"off": 113.3, "def": 110.7, "pace": 97.96, "efg": 52.0, "ts": 56.2, "tov": 13.0, "oreb": 30.9, "fg3_rate": 0.41, "fg3_pct": 37.0, "opp_fg3_pct": 35.3},
    "Indiana Pacers": {"off": 110.4, "def": 111.5, "pace": 97.96, "efg": 54.2, "ts": 57.8, "tov": 14.0, "oreb": 22.7, "fg3_rate": 0.39, "fg3_pct": 36.6, "opp_fg3_pct": 36.2},
    "Memphis Grizzlies": {"off": 116.2, "def": 111.8, "pace": 99.18, "efg": 55.1, "ts": 59.3, "tov": 16.0, "oreb": 33.7, "fg3_rate": 0.40, "fg3_pct": 36.1, "opp_fg3_pct": 35.9},
    "Philadelphia 76ers": {"off": 112.0, "def": 112.6, "pace": 97.96, "efg": 51.4, "ts": 55.7, "tov": 12.0, "oreb": 28.5, "fg3_rate": 0.38, "fg3_pct": 35.7, "opp_fg3_pct": 36.0},
    "Portland Trail Blazers": {"off": 117.7, "def": 113.7, "pace": 97.96, "efg": 55.9, "ts": 60.4, "tov": 16.0, "oreb": 32.3, "fg3_rate": 0.41, "fg3_pct": 36.7, "opp_fg3_pct": 36.4},
    "Los Angeles Lakers": {"off": 120.3, "def": 114.0, "pace": 97.96, "efg": 57.3, "ts": 61.7, "tov": 17.0, "oreb": 35.0, "fg3_rate": 0.39, "fg3_pct": 37.1, "opp_fg3_pct": 36.3},
    "Orlando Magic": {"off": 109.1, "def": 114.1, "pace": 99.18, "efg": 52.4, "ts": 56.0, "tov": 17.0, "oreb": 32.9, "fg3_rate": 0.36, "fg3_pct": 34.8, "opp_fg3_pct": 36.1},
    "Cleveland Cavaliers": {"off": 117.5, "def": 114.7, "pace": 99.18, "efg": 55.1, "ts": 58.2, "tov": 11.0, "oreb": 29.9, "fg3_rate": 0.42, "fg3_pct": 37.6, "opp_fg3_pct": 35.8},
    "Utah Jazz": {"off": 102.9, "def": 115.0, "pace": 100.20, "efg": 49.1, "ts": 53.4, "tov": 16.0, "oreb": 29.6, "fg3_rate": 0.40, "fg3_pct": 34.9, "opp_fg3_pct": 36.6},
    "Miami Heat": {"off": 112.4, "def": 115.0, "pace": 99.18, "efg": 53.6, "ts": 56.9, "tov": 14.0, "oreb": 30.2, "fg3_rate": 0.40, "fg3_pct": 36.3, "opp_fg3_pct": 36.1},
    "Atlanta Hawks": {"off": 112.5, "def": 115.0, "pace": 97.96, "efg": 52.3, "ts": 55.0, "tov": 14.0, "oreb": 32.9, "fg3_rate": 0.39, "fg3_pct": 35.6, "opp_fg3_pct": 36.4},
    "Brooklyn Nets": {"off": 110.0, "def": 115.1, "pace": 99.18, "efg": 52.9, "ts": 57.5, "tov": 17.0, "oreb": 31.5, "fg3_rate": 0.41, "fg3_pct": 35.9, "opp_fg3_pct": 36.5},
    "Denver Nuggets": {"off": 115.9, "def": 115.1, "pace": 99.18, "efg": 55.0, "ts": 59.1, "tov": 13.0, "oreb": 29.7, "fg3_rate": 0.37, "fg3_pct": 37.2, "opp_fg3_pct": 36.2},
    "Washington Wizards": {"off": 107.7, "def": 115.6, "pace": 100.20, "efg": 51.0, "ts": 55.0, "tov": 14.0, "oreb": 28.9, "fg3_rate": 0.39, "fg3_pct": 35.1, "opp_fg3_pct": 36.7},
    "LA Clippers": {"off": 110.0, "def": 115.8, "pace": 99.18, "efg": 54.2, "ts": 58.4, "tov": 18.0, "oreb": 30.8, "fg3_rate": 0.39, "fg3_pct": 36.4, "opp_fg3_pct": 36.2},
    "Phoenix Suns": {"off": 116.5, "def": 116.7, "pace": 97.96, "efg": 55.0, "ts": 58.1, "tov": 13.0, "oreb": 29.6, "fg3_rate": 0.42, "fg3_pct": 37.3, "opp_fg3_pct": 36.5},
    "Toronto Raptors": {"off": 114.7, "def": 118.2, "pace": 97.96, "efg": 51.8, "ts": 55.0, "tov": 14.0, "oreb": 36.4, "fg3_rate": 0.38, "fg3_pct": 35.4, "opp_fg3_pct": 36.6},
    "New Orleans Pelicans": {"off": 111.4, "def": 119.5, "pace": 101.22, "efg": 52.9, "ts": 58.5, "tov": 16.0, "oreb": 29.5, "fg3_rate": 0.38, "fg3_pct": 35.5, "opp_fg3_pct": 36.8},
    "Sacramento Kings": {"off": 108.8, "def": 119.6, "pace": 97.96, "efg": 53.2, "ts": 57.0, "tov": 17.0, "oreb": 29.1, "fg3_rate": 0.40, "fg3_pct": 36.0, "opp_fg3_pct": 36.7},
    "Milwaukee Bucks": {"off": 104.7, "def": 120.6, "pace": 97.96, "efg": 50.1, "ts": 53.6, "tov": 16.0, "oreb": 31.5, "fg3_rate": 0.41, "fg3_pct": 35.8, "opp_fg3_pct": 36.5},
    "Chicago Bulls": {"off": 109.2, "def": 124.2, "pace": 97.96, "efg": 50.3, "ts": 55.1, "tov": 15.0, "oreb": 31.3, "fg3_rate": 0.40, "fg3_pct": 35.5, "opp_fg3_pct": 37.1},
    "Charlotte Hornets": {"off": 103.3, "def": 112.6, "pace": 97.96, "efg": 47.5, "ts": 51.5, "tov": 19.0, "oreb": 35.4, "fg3_rate": 0.41, "fg3_pct": 34.6, "opp_fg3_pct": 36.2}
}

DEFAULT_HOME_STATS = {
    k: {"gp": 5, "off": v["off"] + 1.0, "def": v["def"] - 0.8, "pace": v["pace"], "efg": v["efg"], "ts": v["ts"], "tov": v["tov"], "oreb": v["oreb"], "fg3_rate": v["fg3_rate"], "fg3_pct": v["fg3_pct"] + 0.5, "opp_fg3_pct": v["opp_fg3_pct"] - 0.4}
    for k, v in DEFAULT_OVERALL_STATS.items()
}

DEFAULT_ROAD_STATS = {
    k: {"gp": 5, "off": v["off"] - 1.0, "def": v["def"] + 0.8, "pace": v["pace"], "efg": v["efg"], "ts": v["ts"], "tov": v["tov"], "oreb": v["oreb"], "fg3_rate": v["fg3_rate"], "fg3_pct": v["fg3_pct"] - 0.5, "opp_fg3_pct": v["opp_fg3_pct"] + 0.4}
    for k, v in DEFAULT_OVERALL_STATS.items()
}


class NBABetApp:
    EXPECTED_NBA_TEAMS = set(DEFAULT_OVERALL_STATS.keys())
    REQUIRED_STAT_KEYS = (
        "gp", "off", "def", "pace", "efg", "ts",
        "tov", "oreb", "fg3_rate", "fg3_pct", "opp_fg3_pct"
    )

    def __init__(self, root=None):
        self.root = root or tk.Root()

        self.overall_stats = DEFAULT_OVERALL_STATS.copy()
        self.overall_stats_l10 = DEFAULT_OVERALL_STATS.copy()
        self.home_stats = DEFAULT_HOME_STATS.copy()
        self.road_stats = DEFAULT_ROAD_STATS.copy()
        self.home_stats_l10 = DEFAULT_HOME_STATS.copy()
        self.road_stats_l10 = DEFAULT_ROAD_STATS.copy()
        self.stats_source_label = "Built-in Static DB"

        self.team_id_to_name = {}
        self.slate_games = []
        self.sim_counter = 0
        self.pipeline_running = False

        self.last_sim_data = None
        self.bankroll = 1000.0
        self.placed_bets = []

        self.game_log = []
        self.quarter_hist = []          # [{"gid":..., "date":..., "q":[q1,q2,q3,q4]}]
        self.quarter_scan_through = None
        self.quarter_running = False
        self._quarter_sink = {}
        self._shape_cache = (None, None)
        self.load_data()
        self.load_game_log()
        self.load_archive()
        # Heavy archive merge/write is deferred so it cannot slow the first window paint.
        self.load_quarter_history()
        self.cache_loaded = False
        self.load_cached_stats()

        teams_list = sorted(list(self.overall_stats.keys()))
        self.teams_list = teams_list

        # --- arayüz vekilleri (Kivy ekranı bunlara bağlanır) ---
        self.slate_btn = tk.Proxy(text="TODAY + UPCOMING", state=tk.NORMAL)
        self.fetch_btn = tk.Proxy(text="UPDATE STATS (NBA API)", state=tk.NORMAL)
        self.quarter_btn = tk.Proxy(text="CEYREK VERISI CEK / GUNCELLE", state=tk.NORMAL)
        self.place_bet_btn = tk.Proxy(text="PLACE BET (SAVE)", state=tk.DISABLED)
        self.status_lbl = tk.Proxy(text=f"DB Source: {self.stats_source_label}", fg="#94a3b8")
        self.line_lbl = tk.Proxy(text="Line:", fg="#cbd5e1")

        self.slate_var = tk.StringVar("")
        self.slate_combo = tk.Combo(self.slate_var, ["Auto-loading today's slate after stats update..."])
        self.slate_combo.current(0)
        self.mode_var = tk.StringVar("ensemble")
        self.home_var = tk.StringVar(teams_list[0])
        self.away_var = tk.StringVar(teams_list[1])
        self.h_rest_var = tk.StringVar("1")
        self.a_rest_var = tk.StringVar("1")
        self.bet_type_var = tk.StringVar("UNDER")
        self.empirical_var = tk.BooleanVar(False)

        self.line_entry = tk.Entry("225.5")
        self.odds_entry = tk.Entry("1.90")
        self.market_total_entry = tk.Entry("")
        self.opp_odds_entry = tk.Entry("")
        self.shrink_entry = tk.Entry(str(DEFAULT_SHRINK_K))
        self.sd_entry = tk.Entry("0")
        self.q_thr_entry = tk.Entry(str(QUARTER_THRESHOLD))
        self.q_skip_entry = tk.Entry(str(int(QUARTER_SKIP_P_DEFAULT)))

        self.result_text = tk.TextBuf("""v7.5 Ready.
- Bet Types: OVER / UNDER (Total) + optional HOME ML (Home Win True vs Implied Prob)
- Bet Tracker: Separate Win Rate & Profit breakdown for UNDER, OVER, HOME ML + Test Bets
- Startup pipeline: TODAY + TOMORROW Slate -> NBA Stats API (sequential; no overlap)
- v7.0: kalibre SD, piyasa shrink, ensemble, vig temizleme, slate tarama""")

    def _start_deferred_archive_sync(self):
        # Archive reconciliation can involve a large JSON file; keep it off the UI thread.
        threading.Thread(target=self._archive_sync, daemon=True).start()

    def _cache_is_fresh(self, max_age_hours=4):
        """Return True if cached NBA stats are recent enough to skip a startup refresh."""
        if not getattr(self, "cache_loaded", False):
            return False
        candidates = [STATS_CACHE_FILE, LEGACY_STATS_CACHE_FILE]
        for path in candidates:
            try:
                if not os.path.exists(path):
                    continue
                with open(path, "r", encoding="utf-8") as f:
                    cache = json.load(f)
                stamp = cache.get("updated_at")
                if not stamp:
                    continue
                dt = datetime.datetime.strptime(str(stamp), "%Y-%m-%d %H:%M")
                age = (datetime.datetime.now() - dt).total_seconds() / 3600.0
                return 0 <= age < max_age_hours
            except Exception:
                continue
        return False



    def on_bet_type_change(self):
        if self.bet_type_var.get() == "HOME_ML":
            self.line_entry.config(state=tk.DISABLED)
            self.line_lbl.config(text="Line (N/A):", fg="#64748b")
        else:
            self.line_entry.config(state=tk.NORMAL)
            self.line_lbl.config(text="Line:", fg="#cbd5e1")

    def _call_nba_with_retry(self, label, fn, max_attempts=2, base_delay=1.2):
        last_err = None
        for attempt in range(1, max_attempts + 1):
            try:
                result = fn()
                if result is None:
                    raise ValueError(f"Boş yanıt döndü ({label}).")
                return result
            except Exception as exc:
                last_err = exc
                # Read/connect timeouts are already slow; do not wait and repeat them.
                exc_name = type(exc).__name__.lower()
                exc_text = str(exc).lower()
                is_timeout = ("timeout" in exc_name or "timed out" in exc_text or "read timed out" in exc_text)
                if attempt < max_attempts and not is_timeout:
                    jitter = random.uniform(0.15, 0.45)
                    sleep_sec = (base_delay * (1.5 ** (attempt - 1))) + jitter
                    time.sleep(sleep_sec)
                else:
                    raise RuntimeError(
                        f"[{label}] {attempt} denemede çekilemedi: {type(exc).__name__}: {exc}"
                    ) from exc
        raise RuntimeError(f"[{label}] Beklenmeyen hata: {last_err}")

    def _validate_team_stats_dict(self, profile_name, stats_dict, require_scoring=False):
        if not isinstance(stats_dict, dict) or not stats_dict:
            raise ValueError(f"[{profile_name}] İstatistik sözlüğü boş.")

        found_teams = set(stats_dict.keys())
        missing_teams = sorted(self.EXPECTED_NBA_TEAMS - found_teams)
        if missing_teams:
            raise ValueError(
                f"[{profile_name}] Eksik takımlar ({len(missing_teams)}): {', '.join(missing_teams[:8])}"
            )

        for t_name in sorted(self.EXPECTED_NBA_TEAMS):
            row = stats_dict[t_name]
            for key in self.REQUIRED_STAT_KEYS:
                if key not in row:
                    raise ValueError(f"[{profile_name} | {t_name}] Eksik alan: '{key}'")
                val = row[key]
                if val is None or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
                    raise ValueError(f"[{profile_name} | {t_name}] Geçersiz '{key}' değeri: {val!r}")

            if require_scoring and not row.get("_scoring_loaded", False):
                raise ValueError(f"[{profile_name} | {t_name}] Base/Scoring verisi doğrulanamadı.")

    def _set_busy_buttons(self, busy, stats_text="↻ UPDATE STATS (NBA API)", slate_text="📅 TODAY + UPCOMING"):
        state = tk.DISABLED if busy else tk.NORMAL
        self.fetch_btn.config(state=state, text=stats_text)
        self.slate_btn.config(state=state, text=slate_text)

    def _append_log(self, line):
        self.result_text.config(state=tk.NORMAL)
        self.result_text.insert(tk.END, f"\n{line}")
        self.result_text.see(tk.END)
        self.result_text.config(state=tk.DISABLED)

    def _load_cached_slate(self, max_age_hours=4):
        """Load a recent 7-day schedule cache to avoid slow API calls during startup."""
        try:
            if not os.path.exists(SLATE_CACHE_FILE):
                return False
            with open(SLATE_CACHE_FILE, "r", encoding="utf-8") as f:
                payload = json.load(f)
            stamp = datetime.datetime.fromisoformat(payload.get("saved_at", ""))
            age = (datetime.datetime.now() - stamp).total_seconds() / 3600.0
            games = payload.get("games")
            date_str = payload.get("date_str")
            if age < 0 or age >= max_age_hours or not isinstance(games, list) or not date_str:
                return False
            self._apply_slate_result(date_str, games)
            self._append_log(f"[Cache] Fikstür cache anında yüklendi ({len(games)} maç; {age:.1f} saat önce kaydedildi).")
            return True
        except Exception as exc:
            self._append_log(f"[Cache] Fikstür cache okunamadı; API yenilemesi yapılacak: {exc}")
            return False



    def start_startup_pipeline(self):
        """Cache-first kapalı: açılışta istatistik ve fikstür API'den yenilenir."""
        if self.pipeline_running:
            return
        if not NBA_API_AVAILABLE:
            self.status_lbl.config(
                text=("DB Source: Cached data (offline)" if self.cache_loaded else "DB Source: Built-in data (offline)"),
                fg="#94a3b8"
            )
            self._append_log("[Başlangıç] nba_api bulunamadı; mevcut cache/statik veriler yedek olarak kullanılıyor.")
            return

        self.pipeline_running = True
        self._set_busy_buttons(True, stats_text="FETCHING STATS...", slate_text="FETCHING UPCOMING GAMES...")
        self.status_lbl.config(text="DB Source: API refresh parallelized | UI responsive", fg="#f59e0b")
        self._append_log("[Başlangıç] Önce TODAY + UPCOMING fikstürü çekiliyor; bu tamamlandıktan sonra NBA istatistik API istekleri başlıyor. Cache yalnızca hata durumunda yedek.")
        threading.Thread(target=self._run_startup_pipeline_thread, daemon=True).start()

    def _run_startup_pipeline_thread(self):
        """Startup order: fetch today and tomorrow slate first, then NBA statistics. This is sequential.
        This deliberately serializes the two stages to avoid overlapping NBA Stats
        requests during initial connection and reduce endpoint timeouts.
        """
        slate_result = None
        stats_result = None
        slate_error = None
        stats_error = None

        # Stage 1: Today + tomorrow scoreboard/slate. Finish this stage before
        # any league/team statistics endpoints are requested.
        try:
            self.root.after(0, lambda: self.status_lbl.config(
                text="DB Source: Loading TODAY + UPCOMING first...", fg="#f59e0b"))
            slate_result = self._perform_slate_fetch()
            # Display the slate as soon as stage 1 completes, before stats start.
            if isinstance(slate_result, tuple):
                date_str, games = slate_result
                self.root.after(0, lambda d=date_str, g=games: (
                    self._apply_slate_result(d, g),
                    self._append_log(f"[OK] TODAY + UPCOMING önce yüklendi ({d}): {len(g)} maç.")))
        except Exception as exc:
            slate_error = str(exc)

        # Stage 2: NBA stats API only after slate stage has completed (success
        # or failure). Never run these two API groups concurrently at startup.
        try:
            self.root.after(0, lambda: self.status_lbl.config(
                text="DB Source: Slate done | Updating NBA stats...", fg="#38bdf8"))
            stats_result = self._perform_stats_fetch()
        except Exception as exc:
            stats_error = str(exc)

        self.root.after(0, lambda sr=stats_result, se=stats_error, lr=slate_result, le=slate_error:
                       self._on_startup_refresh_done(sr, se, lr, le))

    def _on_startup_refresh_done(self, stats_result, stats_error, slate_result, slate_error):
        self.pipeline_running = False
        self._set_busy_buttons(False)
        if stats_result:
            self.stats_source_label = f"Live NBA API ({stats_result})"
            self.status_lbl.config(text=f"DB Source: Live NBA API ({stats_result})", fg="#10b981")
            self._append_log(f"[OK] API istatistik güncellemesi tamamlandı ({stats_result}).")
        elif stats_error:
            source = "cache yedek olarak korunuyor" if self.cache_loaded else "yerleşik varsayılan veriler korunuyor"
            self.status_lbl.config(text=f"DB Source: API failed ({source})", fg="#f59e0b")
            self._append_log(f"[API HATA] İstatistik güncellemesi başarısız; {source}: {stats_error}")
        if slate_result and isinstance(slate_result, tuple):
            date_str, games = slate_result
            self._append_log(f"[OK] Fikstür API'den güncellendi ({date_str}): {len(games)} maç.")
        elif slate_error:
            self._append_log(f"[FİKSTÜR HATA] Fikstür güncellenemedi; mevcut görünüm korunuyor: {slate_error}")
        # Açılış sessiz kalır; popup gösterilmez.
        if stats_result and isinstance(slate_result, tuple):
            self.status_lbl.config(text=f"DB Source: Live API refreshed ({stats_result}) | Slate: {len(slate_result[1])} games", fg="#10b981")

    def _on_startup_stats_done(self, now_str):
        self.status_lbl.config(text=f"Startup: Stats OK ({now_str}) -> Fetching slate...", fg="#38bdf8")
        self._append_log(f"[OK] İstatistikler güncellendi ({now_str}). eşleşmeler hemen çekilecek...")

    def _on_startup_pausing_done(self):
        self.status_lbl.config(text="Startup: 3/3 Fetching Today's Slate...", fg="#f59e0b")
        self._append_log("[Eşleşmeler] İstatistik sonrası günün maçları çekiliyor...")

    def _on_startup_slate_done(self, date_str, games):
        self.pipeline_running = False
        self._set_busy_buttons(False)
        self._apply_slate_result(date_str, games)
        summary = (
            f"Tarih: {date_str} | Bulunan Maç Sayısı: {len(games)}\n"
            + ("\n".join(f"  - {g['label']}" for g in games) if games else "  - Bugün maç yok.")
        )
        self._append_log(f"[OK] Eşleşme sonucu ({date_str}): {len(games)} maç çekildi.")
        messagebox.showinfo("Eşleşme Sonucu", f"İstatistik ve eşleşme çekimi tamamlandı.\n\n{summary}{self._slow_pair_summary(games)}")

    def _on_pipeline_error(self, err_msg):
        self.pipeline_running = False
        self._set_busy_buttons(False)
        self.status_lbl.config(text="DB Source: Error (Existing Data Preserved)", fg="#f43f5e")
        solution_hint = self._diagnose_error_solution(err_msg)
        full_msg = f"İşlem başarısız oldu:\n{err_msg}\n\nOlası Neden ve Çözüm:\n{solution_hint}"
        self._append_log(f"[HATA] {err_msg} | Çözüm: {solution_hint}")
        messagebox.showerror("Veri / Eşleşme Çekme Hatası", full_msg)

    def _diagnose_error_solution(self, err_msg):
        low = err_msg.lower()
        if "permission denied" in low or "access is denied" in low or "winerror 5" in low or "errno 13" in low:
            return "NBA API verisi çekilmiş olabilir ancak cache dosyasına yazma izni yok. Cache artık kullanıcı AppData klasörüne yazılır; dosya kilitliyse geçici klasöre yedek kaydeder. Cache yazma hatası veri çekimini başarısız saymamalıdır."
        if "nba_api" in low:
            return "'pip install nba_api' ile kütüphaneyi kurun."
        if "10054" in low or "forcibly closed" in low or "connectionerror" in low:
            return "NBA.com bağlantıyı aniden kapattı. VPN/DNS/proxy ayarını kontrol edin, biraz bekleyip yeniden deneyin."
        if "timeout" in low or "timed out" in low or "connection" in low or "read" in low:
            return "NBA.com Stats API yanıtı gecikti veya ağ bağlantısı kesildi. İnternetinizi kontrol edip birkaç saniye sonra tekrar deneyin."
        if "429" in low or "rate" in low or "too many" in low:
            return "NBA.com istek sınırı (rate limit) veya geçici engel uyguladı. 20-30 saniye bekleyip yeniden deneyin."
        if "eksik takımlar" in low or "eksik alan" in low or "scoring" in low or "base" in low or "fg3_pct" in low:
            return "NBA.com endpoint verisinde eksik takım/alan/base/scoring kaydı döndü. Sezon başı veri yayınını veya API şemasını kontrol edin."
        if "rest" in low or "gamelog" in low or "scoreboard" in low:
            return "Fikstür (ScoreboardV2) veya takım maç geçmişi (TeamGameLog) çekilemedi. Tarih/sezon erişimini ve bağlantıyı kontrol edin."
        return "Hata detayındaki uç noktayı kontrol edin; mevcut çalışan verileriniz korunmuştur."

    def _parse_rest_days(self, rest_str):
        if not rest_str:
            return 1
        s = rest_str.strip()
        if s.startswith("0"):
            return 0
        if s.startswith("2"):
            return 2
        return 1

    def _format_rest_label(self, days):
        if days <= 0:
            return "0 (B2B)"
        if days >= 2:
            return "2+"
        return "1"

    def _get_rest_adjustments(self, rest_days, is_home=True):
        """Returns (off_rtg_delta, pace_delta)."""
        if rest_days <= 0:
            off_pen = -2.1 if not is_home else -1.6
            return off_pen, -0.8
        if rest_days >= 2:
            return +0.5, +0.2
        return 0.0, 0.0

    def load_data(self):
        if os.path.exists(DATA_FILE):
            try:
                with open(DATA_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.bankroll = data.get("bankroll", 1000.0)
                    self.placed_bets = data.get("bets", [])
            except Exception:
                pass

    def save_data(self):
        try:
            data = {"bankroll": self.bankroll, "bets": self.placed_bets}
            with open(DATA_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
        except Exception as e:
            print(f"Kayıt hatası: {e}")

    def load_cached_stats(self):
        # Try the new user-writable cache first, then legacy cache in working folder.
        candidates = [STATS_CACHE_FILE, LEGACY_STATS_CACHE_FILE]
        for cache_path in candidates:
            if not os.path.exists(cache_path):
                continue
            try:
                with open(cache_path, "r", encoding="utf-8") as f:
                    cache = json.load(f)
                if all(k in cache for k in ("overall", "overall_l10", "home", "road", "home_l10", "road_l10")):
                    self.overall_stats = cache["overall"]
                    self.overall_stats_l10 = cache["overall_l10"]
                    self.home_stats = cache["home"]
                    self.road_stats = cache["road"]
                    self.home_stats_l10 = cache["home_l10"]
                    self.road_stats_l10 = cache["road_l10"]
                    self.team_id_to_name = cache.get("team_id_map", {})
                    self.stats_source_label = f"Cached Live NBA API ({cache.get('updated_at', 'Saved')})"
                    self.cache_loaded = True
                    return
            except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
                try:
                    print(f"Cache okunamadı ({cache_path}): {exc}")
                except Exception:
                    pass

    def start_fetch_thread(self):
        if self.pipeline_running:
            return
        if not NBA_API_AVAILABLE:
            messagebox.showerror(
                "nba_api Bulunamadı",
                "Sistemde 'nba_api' kütüphanesi yüklü değil.\n\nÇözüm: Terminale 'pip install nba_api' yazın."
            )
            return
        self.pipeline_running = True
        self._set_busy_buttons(True, stats_text="FETCHING...")
        self.status_lbl.config(text="DB Source: Connecting to NBA.com Stats API...", fg="#f59e0b")
        threading.Thread(target=self._fetch_stats_only_worker, daemon=True).start()

    def _fetch_stats_only_worker(self):
        try:
            now_str = self._perform_stats_fetch()
            self.root.after(0, lambda s=now_str: self._on_fetch_success(s))
        except Exception as exc:
            err_msg = str(exc)
            self.root.after(0, lambda m=err_msg: self._on_pipeline_error(m))

    def build_team_stats_from_rows(self, adv_rows, ff_rows=None, sc_rows=None, bs_rows=None, id_map=None, require_scoring=False):
        if not adv_rows:
            raise ValueError("Advanced istatistik satırları boş döndü.")
        if ff_rows is None or not ff_rows:
            raise ValueError("Four Factors istatistik satırları boş döndü.")
        if require_scoring and (bs_rows is None or not bs_rows):
            raise ValueError("Base istatistik satırları boş döndü.")

        ff_map = {row["TEAM_NAME"]: row for row in ff_rows if "TEAM_NAME" in row}
        bs_map = {row["TEAM_NAME"]: row for row in (bs_rows or []) if "TEAM_NAME" in row}
        sc_map = {row["TEAM_NAME"]: row for row in (sc_rows or []) if "TEAM_NAME" in row}
        result = {}

        for row in adv_rows:
            t_name = row.get("TEAM_NAME")
            if not t_name:
                continue
            if id_map is not None and "TEAM_ID" in row:
                try:
                    id_map[int(row["TEAM_ID"])] = t_name
                except Exception as exc:
                    raise ValueError(f"[{t_name}] Geçersiz TEAM_ID: {row.get('TEAM_ID')!r}") from exc

            if t_name not in ff_map:
                raise ValueError(f"[{t_name}] Four Factors kaydı bulunamadı.")
            if require_scoring and t_name not in bs_map:
                raise ValueError(f"[{t_name}] Base kaydı bulunamadı.")

            f_row = ff_map[t_name]
            b_row = bs_map.get(t_name, {})
            s_row = sc_map.get(t_name, {})

            # 3PT oran alanı: PCT_FGA_3PT -> FG3A_RATE -> FG3A / FGA fallback
            raw_fg3a_share = s_row.get("PCT_FGA_3PT", row.get("FG3A_RATE"))
            if raw_fg3a_share is None and b_row.get("FG3A") is not None and b_row.get("FGA") and float(b_row["FGA"]) > 0:
                raw_fg3a_share = float(b_row["FG3A"]) / float(b_row["FGA"])
            if raw_fg3a_share is None:
                raise ValueError(f"[{t_name}] 3PT oran alanı (PCT_FGA_3PT / FG3A_RATE / FG3A/FGA) eksik.")
            fg3a_share_f = float(raw_fg3a_share)
            fg3a_rate = fg3a_share_f * 100.0 if fg3a_share_f <= 1.0 else fg3a_share_f

            # FG3_PCT: Base FG3_PCT -> Base/Scoring/Advanced FG3M / FG3A -> Scoring/Advanced FG3_PCT fallback
            raw_fg3_pct = b_row.get("FG3_PCT")
            if raw_fg3_pct is None:
                fg3m = b_row.get("FG3M", s_row.get("FG3M", row.get("FG3M")))
                fg3a = b_row.get("FG3A", s_row.get("FG3A", row.get("FG3A")))
                if fg3m is not None and fg3a is not None and float(fg3a) > 0:
                    raw_fg3_pct = float(fg3m) / float(fg3a)
            if raw_fg3_pct is None:
                raw_fg3_pct = s_row.get("FG3_PCT", row.get("FG3_PCT"))
            if raw_fg3_pct is None:
                raise ValueError(f"[{t_name}] FG3_PCT eksik.")
            fg3_pct_f = float(raw_fg3_pct)
            fg3_pct = fg3_pct_f * 100.0 if fg3_pct_f <= 1.0 else fg3_pct_f

            if require_scoring:
                raw_opp_fg3 = s_row.get("OPP_FG3_PCT")
                if raw_opp_fg3 is None:
                    raw_opp_fg3 = self.overall_stats.get(t_name, DEFAULT_OVERALL_STATS.get(t_name, {})).get("opp_fg3_pct")
                if raw_opp_fg3 is None:
                    raise ValueError(f"[{t_name}] OPP_FG3_PCT eksik.")
                opp_fg3_f = float(raw_opp_fg3)
                opp_fg3_pct = opp_fg3_f * 100.0 if opp_fg3_f <= 1.0 else opp_fg3_f
            else:
                base_opp = self.overall_stats.get(t_name, DEFAULT_OVERALL_STATS.get(t_name, {})).get("opp_fg3_pct")
                if base_opp is None:
                    raise ValueError(f"[{t_name}] Referans opp_fg3_pct bulunamadı.")
                opp_fg3_pct = float(base_opp)

            result[t_name] = {
                "gp": int(row.get("GP")),
                "off": float(row.get("OFF_RATING")),
                "def": float(row.get("DEF_RATING")),
                "pace": float(row.get("PACE")),
                "efg": float(row.get("EFG_PCT")) * 100.0,
                "ts": float(row.get("TS_PCT")) * 100.0,
                "tov": float(f_row.get("TM_TOV_PCT")) * 100.0,
                "oreb": float(f_row.get("OREB_PCT")) * 100.0,
                "opp_efg": float(f_row.get("OPP_EFG_PCT")) * 100.0,
                "opp_tov": float(f_row.get("OPP_TOV_PCT")) * 100.0,
                "opp_oreb": float(f_row.get("OPP_OREB_PCT")) * 100.0,
                "fg3_rate": fg3a_rate / 100.0,
                "fg3_pct": fg3_pct,
                "opp_fg3_pct": opp_fg3_pct,
                "_scoring_loaded": bool(require_scoring and t_name in bs_map)
            }
        return result

    def _perform_stats_fetch(self):
        now = datetime.datetime.now()
        season_start = now.year if now.month >= 10 else now.year - 1
        season_label = f"{season_start}-{str(season_start + 1)[-2:]}"
        id_map = {}

        def parse_endpoint(profile_name, last_n=0, location="", include_scoring=True):
            adv_rows = self._call_nba_with_retry(
                f"{profile_name} | Advanced",
                lambda: leaguedashteamstats.LeagueDashTeamStats(
                    season=season_label,
                    measure_type_detailed_defense="Advanced",
                    season_type_all_star="Regular Season",
                    last_n_games=last_n,
                    location_nullable=location,
                    timeout=12
                ).get_normalized_dict().get("LeagueDashTeamStats", [])
            )

            ff_rows = self._call_nba_with_retry(
                f"{profile_name} | Four Factors",
                lambda: leaguedashteamstats.LeagueDashTeamStats(
                    season=season_label,
                    measure_type_detailed_defense="Four Factors",
                    season_type_all_star="Regular Season",
                    last_n_games=last_n,
                    location_nullable=location,
                    timeout=12
                ).get_normalized_dict().get("LeagueDashTeamStats", [])
            )

            bs_rows = None
            if include_scoring:
                bs_rows = self._call_nba_with_retry(
                    f"{profile_name} | Base",
                    lambda: leaguedashteamstats.LeagueDashTeamStats(
                        season=season_label,
                        measure_type_detailed_defense="Base",
                        season_type_all_star="Regular Season",
                        last_n_games=last_n,
                        location_nullable=location,
                        timeout=12
                    ).get_normalized_dict().get("LeagueDashTeamStats", [])
                )

            built = self.build_team_stats_from_rows(
                adv_rows, ff_rows=ff_rows, sc_rows=None, bs_rows=bs_rows, id_map=id_map, require_scoring=include_scoring
            )
            self._validate_team_stats_dict(profile_name, built, require_scoring=include_scoring)
            return built

        # Fetch independent profiles concurrently (bounded to 3 profiles to avoid API overload).
        from concurrent.futures import ThreadPoolExecutor
        profiles = [
            ("overall", "Overall Season", 0, ""),
            ("overall_l10", "Overall L10", 10, ""),
            ("home", "Home Season", 0, "Home"),
            ("road", "Road Season", 0, "Road"),
            ("home_l10", "Home L10", 10, "Home"),
            ("road_l10", "Road L10", 10, "Road"),
        ]
        fetched_profiles = {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            future_map = {
                pool.submit(parse_endpoint, label, last_n, location, True): key
                for key, label, last_n, location in profiles
            }
            for future, key in future_map.items():
                fetched_profiles[key] = future.result()
        new_overall = fetched_profiles["overall"]
        new_overall_l10 = fetched_profiles["overall_l10"]
        new_home = fetched_profiles["home"]
        new_road = fetched_profiles["road"]
        new_home_l10 = fetched_profiles["home_l10"]
        new_road_l10 = fetched_profiles["road_l10"]

        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        self.overall_stats = new_overall
        self.overall_stats_l10 = new_overall_l10
        self.home_stats = new_home
        self.road_stats = new_road
        self.home_stats_l10 = new_home_l10
        self.road_stats_l10 = new_road_l10
        self.team_id_to_name = id_map

        cache_payload = {
            "schema_version": 5,
            "updated_at": now_str,
            "overall": new_overall,
            "overall_l10": new_overall_l10,
            "home": new_home,
            "road": new_road,
            "home_l10": new_home_l10,
            "road_l10": new_road_l10,
            "team_id_map": id_map
        }
        # Cache failure must not fail a successful API fetch. Atomic replace avoids
        # half-written JSON if the process closes/crashes during write.
        cache_saved = False
        cache_errors = []
        cache_targets = [STATS_CACHE_FILE, os.path.join(tempfile.gettempdir(), "nba_stats_cache.json")]
        for target in cache_targets:
            try:
                folder = os.path.dirname(target)
                if folder:
                    os.makedirs(folder, exist_ok=True)
                tmp_target = target + f".tmp_{os.getpid()}"
                with open(tmp_target, "w", encoding="utf-8") as f:
                    json.dump(cache_payload, f, ensure_ascii=False, indent=2)
                    f.flush()
                    try:
                        os.fsync(f.fileno())
                    except OSError:
                        pass
                os.replace(tmp_target, target)
                cache_saved = True
                break
            except (OSError, PermissionError) as cache_exc:
                cache_errors.append(f"{target}: {cache_exc}")
                try:
                    if 'tmp_target' in locals() and os.path.exists(tmp_target):
                        os.remove(tmp_target)
                except OSError:
                    pass
        if not cache_saved:
            print("NBA API verisi alındı, cache yazılamadı (işlem devam ediyor): " + " | ".join(cache_errors))

        return now_str

    def _on_fetch_success(self, now_str):
        self.pipeline_running = False
        self._set_busy_buttons(False)
        self.status_lbl.config(text=f"DB Source: Live NBA API ({now_str})", fg="#10b981")
        self._append_log(f"[OK] Tüm istatistik profilleri eksiksiz güncellendi ({now_str}).")
        messagebox.showinfo("Başarılı", "NBA.com üzerinden tüm sezon, L10, ev/deplasman ve şut profilleri eksiksiz güncellendi.")

    def start_slate_thread(self):
        if self.pipeline_running:
            return
        if not NBA_API_AVAILABLE:
            messagebox.showerror("nba_api Bulunamadı", "Günlük fikstür çekmek için 'nba_api' kurulu olmalıdır:\npip install nba_api")
            return
        self.pipeline_running = True
        self._set_busy_buttons(True, slate_text="LOADING...")
        self.status_lbl.config(text="Fetching Today's Slate from NBA API...", fg="#f59e0b")
        threading.Thread(target=self._fetch_slate_only_worker, daemon=True).start()

    def _fetch_slate_only_worker(self):
        try:
            date_str, games = self._perform_slate_fetch()
            self.root.after(0, lambda d=date_str, g=games: self._on_slate_loaded_manual(d, g))
        except Exception as exc:
            err_msg = str(exc)
            self.root.after(0, lambda m=err_msg: self._on_pipeline_error(m))

    def _estimate_rest_days_for_team(self, team_id, game_date_obj, team_label="", gamelog_rows=None):
        """Estimate rest days before a target date using one recent team game log."""
        if not team_id or not game_date_obj:
            raise ValueError(f"[{team_label}] Dinlenme günü hesabı için takım ID veya maç tarihi eksik.")
        if gamelog_rows is None:
            gamelog_rows = self._call_nba_with_retry(
                f"TeamGameLog ({team_label} | ID:{team_id})",
                lambda: teamgamelog.TeamGameLog(
                    team_id=int(team_id), season_type_all_star="Regular Season", timeout=25
                ).get_normalized_dict().get("TeamGameLog", [])
            )
        latest_before = None
        for row in gamelog_rows:
            raw_dt = row.get("GAME_DATE", "")
            if not raw_dt:
                continue
            last_dt = None
            for fmt in ("%b %d, %Y", "%Y-%m-%d"):
                try:
                    last_dt = datetime.datetime.strptime(raw_dt.strip(), fmt).date()
                    break
                except ValueError:
                    continue
            if last_dt and last_dt < game_date_obj and (latest_before is None or last_dt > latest_before):
                latest_before = last_dt
        if latest_before:
            diff_days = (game_date_obj - latest_before).days - 1
            return max(0, min(diff_days, 3))
        raise RuntimeError(f"[{team_label}] {game_date_obj} öncesi geçerli geçmiş maç tarihi bulunamadı.")


    def _perform_slate_fetch(self):
        """Fetch today and tomorrow only; cache team logs once for rest calculations."""
        try:
            from zoneinfo import ZoneInfo
            target_date_obj = datetime.datetime.now(ZoneInfo("America/New_York")).date()
        except Exception:
            target_date_obj = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-5))).date()

        team_lookup = {int(k): v for k, v in self.team_id_to_name.items()}
        day_headers = []
        day_lines = []
        date_labels = []
        fetch_errors = []
        # Fetch only today and tomorrow, concurrently, to reduce API load and startup delay.
        from concurrent.futures import ThreadPoolExecutor
        date_jobs = []
        for offset in range(2):
            game_date_obj = target_date_obj + datetime.timedelta(days=offset)
            date_str = game_date_obj.strftime("%m/%d/%Y")
            date_jobs.append((date_str, game_date_obj))

        def fetch_scoreboard(date_str):
            return self._call_nba_with_retry(
                f"ScoreboardV2 ({date_str})",
                lambda: scoreboardv2.ScoreboardV2(game_date=date_str, timeout=9).get_normalized_dict(),
                max_attempts=1, base_delay=0.3
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {pool.submit(fetch_scoreboard, date_str): (date_str, game_date_obj)
                      for date_str, game_date_obj in date_jobs}
            results = {}
            for fut, (date_str, game_date_obj) in futures.items():
                try:
                    results[date_str] = fut.result()
                except Exception as exc:
                    fetch_errors.append(f"{date_str}: {exc}")
        # Keep date order despite parallel completion.
        for date_str, game_date_obj in date_jobs:
            sb = results.get(date_str)
            if not sb:
                continue
            headers = sb.get("GameHeader") or []
            lines = sb.get("LineScore") or []
            if headers:
                day_headers.append((date_str, game_date_obj, headers))
                day_lines.extend(lines)
                date_labels.append(date_str)

        if not day_headers:
            if fetch_errors:
                raise RuntimeError("Bugün/yarın fikstürü alınamadı: " + " | ".join(fetch_errors[:2]))
            return target_date_obj.strftime("%m/%d/%Y"), []

        for row in day_lines:
            tid = row.get("TEAM_ID")
            city = row.get("TEAM_CITY_NAME", "").strip()
            nick = row.get("TEAM_NICKNAME", "").strip()
            full_name = f"{city} {nick}".strip()
            if tid and full_name in self.EXPECTED_NBA_TEAMS:
                team_lookup[int(tid)] = full_name

        matchups = []
        for date_str, game_date_obj, headers in day_headers:
            for idx, gh in enumerate(headers, start=1):
                h_id, a_id = gh.get("HOME_TEAM_ID"), gh.get("VISITOR_TEAM_ID")
                h_name = team_lookup.get(int(h_id)) if h_id is not None else None
                a_name = team_lookup.get(int(a_id)) if a_id is not None else None
                if h_name not in self.EXPECTED_NBA_TEAMS or a_name not in self.EXPECTED_NBA_TEAMS:
                    continue
                matchups.append((date_str, game_date_obj, h_id, h_name, a_id, a_name))

        if not matchups:
            return target_date_obj.strftime("%m/%d/%Y"), []

        team_requests = {}
        for _, _, h_id, h_name, a_id, a_name in matchups:
            team_requests[int(h_id)] = h_name
            team_requests[int(a_id)] = a_name
        # Fetch each team's recent log once, then calculate rest days for all scheduled dates.
        from concurrent.futures import ThreadPoolExecutor
        team_logs, team_log_errors = {}, {}
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {
                pool.submit(self._call_nba_with_retry, f"TeamGameLog ({name} | ID:{tid})", 
                    lambda tid=tid: teamgamelog.TeamGameLog(team_id=int(tid), season_type_all_star="Regular Season", timeout=18).get_normalized_dict().get("TeamGameLog", []), max_attempts=1, base_delay=0.3): tid
                for tid, name in team_requests.items()
            }
            for fut, tid in futures.items():
                try:
                    team_logs[tid] = fut.result()
                except Exception as exc:
                    team_log_errors[tid] = exc

        games = []
        for date_str, game_date_obj, h_id, h_name, a_id, a_name in matchups:
            try:
                h_rest = self._estimate_rest_days_for_team(h_id, game_date_obj, h_name, team_logs.get(int(h_id)))
                a_rest = self._estimate_rest_days_for_team(a_id, game_date_obj, a_name, team_logs.get(int(a_id)))
            except Exception:
                # Keep the scheduled game even if rest-day stats fail; use neutral defaults.
                h_rest = a_rest = 1
            games.append({
                "home": h_name, "away": a_name,
                "h_rest": h_rest, "a_rest": a_rest,
                "game_date": date_str,
                "label": f"[{date_str}] {a_name} (Rest:{a_rest}) @ {h_name} (Rest:{h_rest})"
            })
        # Put today's games first, then upcoming days chronologically.
        result_date = target_date_obj.strftime("%m/%d/%Y")
        # Persist schedule cache so subsequent launches can render it immediately without API calls.
        try:
            os.makedirs(APP_CACHE_DIR, exist_ok=True)
            payload = {"saved_at": datetime.datetime.now().isoformat(timespec="seconds"), "date_str": result_date, "games": games}
            tmp_path = SLATE_CACHE_FILE + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            os.replace(tmp_path, SLATE_CACHE_FILE)
        except Exception as cache_exc:
            print(f"[Cache] Fikstür cache kaydedilemedi (API sonucu kullanılmaya devam): {cache_exc}")
        return result_date, games



    def _apply_slate_result(self, date_str, games):
        self.slate_games = games
        self._start_game_logging(date_str, games)
        if not games:
            self.slate_combo["values"] = [f"No NBA games scheduled for {date_str}"]
            self.slate_combo.current(0)
            return

        labels = [g["label"] for g in games]
        self.slate_combo["values"] = labels
        self.slate_combo.current(0)
        self.on_slate_selected()

    def _on_slate_loaded_manual(self, date_str, games):
        self.pipeline_running = False
        self._set_busy_buttons(False)
        self._apply_slate_result(date_str, games)
        self._append_log(f"[OK] Eşleşme sonucu ({date_str}): {len(games)} maç çekildi.")
        if games:
            messagebox.showinfo("Eşleşme Sonucu", f"{date_str} için {len(games)} maç çekildi.{self._slow_pair_summary(games)}")
        else:
            messagebox.showinfo("Eşleşme Sonucu", f"{date_str} tarihinde NBA maçı bulunmuyor.")

    def on_slate_selected(self, event=None):
        idx = self.slate_combo.current()
        if 0 <= idx < len(self.slate_games):
            g = self.slate_games[idx]
            self.home_var.set(g["home"])
            self.away_var.set(g["away"])
            self.h_rest_var.set(self._format_rest_label(g["h_rest"]))
            self.a_rest_var.set(self._format_rest_label(g["a_rest"]))

    def get_shrinkage_stat(self, stat_key, split_dict, overall_dict, min_gp=8):
        gp = split_dict.get("gp", 0)
        split_val = split_dict.get(stat_key, overall_dict.get(stat_key, 0.0))
        overall_val = overall_dict.get(stat_key, split_val)
        
        if gp >= min_gp:
            return split_val
        else:
            weight = gp / min_gp
            return (split_val * weight) + (overall_val * (1 - weight))

    def _compute_expected_pace(self, h_pace, a_pace, avg_league_pace):
        """Blends arithmetic pace with lower-pace control weight so disciplined half-court teams have realistic pull."""
        arith_pace = (h_pace + a_pace) / 2.0
        min_pace = min(h_pace, a_pace)
        pull_weight = max(0.0, min(0.25, (avg_league_pace - min_pace) * 0.04))
        return (arith_pace * (1.0 - pull_weight)) + (min_pace * pull_weight)

    def _compute_three_point_matchup_delta(self, shooter_data, opp_data, avg_3p_rate, avg_opp_3p_pct):
        """Small efficiency modifier based on 3PT volume vs opponent 3PT perimeter defense."""
        s_3p_rate = shooter_data.get("fg3_rate", avg_3p_rate)
        opp_3p_def = opp_data.get("opp_fg3_pct", avg_opp_3p_pct)
        s_3p_pct = shooter_data.get("fg3_pct", avg_opp_3p_pct)

        vol_factor = max(0.5, min(1.5, s_3p_rate / max(0.25, avg_3p_rate)))
        def_diff = (opp_3p_def - avg_opp_3p_pct) * 0.045
        eff_diff = (s_3p_pct - avg_opp_3p_pct) * 0.025
        return (def_diff + eff_diff) * vol_factor

    def _empirical_residuals(self):
        # Kayıtlı bahislerden (gerçek toplam - tahmin edilen toplam) hataları
        res = []
        for b in self.placed_bets:
            act = b.get("actual_total")
            proj = b.get("proj_total", 0.0)
            try:
                if act is None or proj is None or float(proj) <= 0:
                    continue
                res.append(float(act) - float(proj))
            except (TypeError, ValueError):
                continue
        return np.array(res, dtype=float)

    def calibrated_total_sd(self, default=DEFAULT_TOTAL_SD, prior_n=40):
        # Az veri varsa varsayılana yaslanır; veri arttıkça kendi hata sapmanı kullanır
        resid = self._empirical_residuals()
        if len(resid) < 10:
            return default
        sd = float(np.std(resid, ddof=1))
        w = len(resid) / (len(resid) + prior_n)
        blended = w * sd + (1.0 - w) * default
        return max(MIN_TOTAL_SD, min(MAX_TOTAL_SD, blended))

    @staticmethod
    def _logit(p):
        p_c = min(1.0 - 1e-6, max(1e-6, float(p)))
        return math.log(p_c / (1.0 - p_c))

    @staticmethod
    def _inv_logit(z):
        if z >= 0:
            ez = math.exp(-z)
            return 1.0 / (1.0 + ez)
        ez = math.exp(z)
        return ez / (1.0 + ez)

    def _blend_prob_logit(self, p_model, p_novig, weight_novig=NOVIG_BLEND_W):
        z = (1.0 - weight_novig) * self._logit(p_model) + weight_novig * self._logit(p_novig)
        return self._inv_logit(z)

    def run_single_mode_sim(self, home, away, bet_choice, line, odds, mode, h_rest=1, a_rest=1, sim_salt=0,
                            market_total=None, opp_odds=None, shrink_k=DEFAULT_SHRINK_K,
                            sd_override=0.0, use_empirical=False):
        keys_to_process = ["off", "def", "pace", "efg", "ts", "tov", "oreb", "opp_efg", "opp_tov", "opp_oreb", "fg3_rate", "fg3_pct", "opp_fg3_pct"]
        
        if mode in ("split_season", "split_l10"):
            if mode == "split_season":
                raw_h = self.home_stats.get(home, self.overall_stats[home])
                raw_a = self.road_stats.get(away, self.overall_stats[away])
                shrink_min = 8
                tag = "Full Season Splits"
            else:
                raw_h = self.home_stats_l10.get(home, self.overall_stats[home])
                raw_a = self.road_stats_l10.get(away, self.overall_stats[away])
                shrink_min = 5
                tag = "Last 10 Splits"
            
            h_data = {}
            a_data = {}
            for k in keys_to_process:
                if k in raw_h or k in self.overall_stats[home]:
                    h_data[k] = self.get_shrinkage_stat(k, raw_h, self.overall_stats[home], min_gp=shrink_min)
                if k in raw_a or k in self.overall_stats[away]:
                    a_data[k] = self.get_shrinkage_stat(k, raw_a, self.overall_stats[away], min_gp=shrink_min)
                
            h_gp = raw_h.get("gp", 0)
            a_gp = raw_a.get("gp", 0)
            mode_desc = f"{tag} (H-GP:{h_gp}, A-GP:{a_gp} | Rest:{h_rest}v{a_rest})"
        else:
            h_data = self.overall_stats_l10.get(home, self.overall_stats[home]).copy()
            a_data = self.overall_stats_l10.get(away, self.overall_stats[away]).copy()
            mode_desc = f"Overall L10 + Home Court Adv (Rest:{h_rest}v{a_rest})"

        # Dinamik lig ortalamaları
        league_avg_rtg = float(np.mean([v["off"] for v in self.overall_stats.values()]))
        avg_league_pace = float(np.mean([v["pace"] for v in self.overall_stats.values()]))
        avg_league_oreb = float(np.mean([v.get("oreb", 30.0) for v in self.overall_stats.values()]))
        avg_league_tov = float(np.mean([v.get("tov", 14.5) for v in self.overall_stats.values()]))
        avg_league_ts = float(np.mean([v.get("ts", 57.5) for v in self.overall_stats.values()]))
        avg_3p_rate = float(np.mean([v.get("fg3_rate", 0.39) for v in self.overall_stats.values()]))
        avg_opp_3p_pct = float(np.mean([v.get("opp_fg3_pct", 36.2) for v in self.overall_stats.values()]))

        # Rest days / B2B ayarlamaları
        h_off_rest, h_pace_rest = self._get_rest_adjustments(h_rest, is_home=True)
        a_off_rest, a_pace_rest = self._get_rest_adjustments(a_rest, is_home=False)

        h_eff_pace = max(88.0, h_data["pace"] + h_pace_rest)
        a_eff_pace = max(88.0, a_data["pace"] + a_pace_rest)
        exp_pace = self._compute_expected_pace(h_eff_pace, a_eff_pace, avg_league_pace)

        h_eff_off = h_data["off"] + h_off_rest
        a_eff_off = a_data["off"] + a_off_rest

        h_base_rtg = (h_eff_off * a_data["def"]) / league_avg_rtg
        a_base_rtg = (a_eff_off * h_data["def"]) / league_avg_rtg

        a_def_resistance = league_avg_rtg / max(95.0, a_data["def"])
        h_def_resistance = league_avg_rtg / max(95.0, h_data["def"])

        if "opp_oreb" in a_data and "opp_tov" in a_data:
            h_reb_edge = ((h_data["oreb"] - avg_league_oreb) + (a_data["opp_oreb"] - avg_league_oreb)) * 0.06
            h_tov_edge = ((h_data["tov"] - avg_league_tov) + (a_data["opp_tov"] - avg_league_tov)) * 0.10
            a_reb_edge = ((a_data["oreb"] - avg_league_oreb) + (h_data["opp_oreb"] - avg_league_oreb)) * 0.06
            a_tov_edge = ((a_data["tov"] - avg_league_tov) + (h_data["opp_tov"] - avg_league_tov)) * 0.10
            h_pos_edge = h_reb_edge - h_tov_edge
            a_pos_edge = a_reb_edge - a_tov_edge
        else:
            h_pos_edge = (((h_data["oreb"] - avg_league_oreb) * 0.08) - ((h_data["tov"] - avg_league_tov) * 0.15)) / a_def_resistance
            a_pos_edge = (((a_data["oreb"] - avg_league_oreb) * 0.08) - ((a_data["tov"] - avg_league_tov) * 0.15)) / h_def_resistance

        # Şut kalitesi (TS%) ve 3lük eşleşme düzeltmesi
        h_ts_edge = (h_data.get("ts", avg_league_ts) - avg_league_ts) * 0.08
        a_ts_edge = (a_data.get("ts", avg_league_ts) - avg_league_ts) * 0.08
        h_3p_edge = self._compute_three_point_matchup_delta(h_data, a_data, avg_3p_rate, avg_opp_3p_pct)
        a_3p_edge = self._compute_three_point_matchup_delta(a_data, h_data, avg_3p_rate, avg_opp_3p_pct)

        # Saha avantajı: overall modda tam etki (1.3), split modlarda split verisiyle çift sayımı önlemek için hafif etki (0.35)
        home_court_adv = 1.3 if mode == "overall" else 0.35

        # #1: Zero-sum kalibre eşleşme düzeltmesi (çift sayım ve toplam şişmesini engeller)
        raw_h_extra = h_pos_edge + h_ts_edge + h_3p_edge
        raw_a_extra = a_pos_edge + a_ts_edge + a_3p_edge
        mean_extra = 0.5 * (raw_h_extra + raw_a_extra)
        h_extra = EXTRA_EDGE_W * (raw_h_extra - mean_extra)
        a_extra = EXTRA_EDGE_W * (raw_a_extra - mean_extra)

        h_exp_rtg = max(85.0, h_base_rtg + h_extra + home_court_adv)
        a_exp_rtg = max(85.0, a_base_rtg + a_extra - home_court_adv)

        h_pts_mean = h_exp_rtg * (exp_pace / 100.0)
        a_pts_mean = a_exp_rtg * (exp_pace / 100.0)

        # v7.5: Tempo düzeltmesi. 3 sezon backtest: gerçek toplam, tempoya modelin varsaydığından ~2.9 puan/birim daha duyarlı.
        # Aritmetik tempo kullanılır (backtest ile tutarlı); iki takıma eşit bölünür, marj etkilenmez.
        pace_adj = 0.0
        if bet_choice != "HOME_ML" and PACE_SLOPE:
            pace_x = (h_eff_pace + a_eff_pace) / 2.0 - avg_league_pace
            pace_adj = max(-PACE_ADJ_CAP, min(PACE_ADJ_CAP, PACE_SLOPE * pace_x))
            h_pts_mean += pace_adj / 2.0
            a_pts_mean += pace_adj / 2.0

        # #4: Piyasa ana toplamına çekme (shrinkage) + 7+ puan sapmada otomatik şüphe freni
        raw_total_model = h_pts_mean + a_pts_mean
        shrink_applied = False
        brake_applied = False
        k_effective = min(1.0, max(0.0, float(shrink_k)))
        if bet_choice != "HOME_ML" and market_total is not None and market_total > 0:
            if abs(raw_total_model - float(market_total)) > AUTO_BRAKE_GAP and k_effective > AUTO_BRAKE_MAX_K:
                k_effective = AUTO_BRAKE_MAX_K
                brake_applied = True
            adj_total = float(market_total) + k_effective * (raw_total_model - float(market_total))
            delta_total = adj_total - raw_total_model
            h_pts_mean += delta_total / 2.0
            a_pts_mean += delta_total / 2.0
            shrink_applied = True

        # #1: 3PT hacim varyansı dahil kalibre standart sapma
        avg_tov = (h_data["tov"] + a_data["tov"]) / 2.0
        avg_match_3p_rate = (h_data.get("fg3_rate", avg_3p_rate) + a_data.get("fg3_rate", avg_3p_rate)) / 2.0
        rating_gap = abs(h_pts_mean - a_pts_mean)
        base_std = self.calibrated_total_sd()
        pace_factor = (exp_pace - avg_league_pace) * 0.16
        tov_volatility = (avg_tov - avg_league_tov) * 0.20
        three_pt_volatility = (avg_match_3p_rate - avg_3p_rate) * 6.0
        blowout_factor = -min(0.8, max(0.0, (rating_gap - 6.0) * 0.06))
        std_dev = min(MAX_TOTAL_SD + 2.0, max(MIN_TOTAL_SD, base_std + pace_factor + tov_volatility + three_pt_volatility + blowout_factor))
        if sd_override and sd_override > 0:
            std_dev = float(sd_override)

        simulations = 50000
        seed_text = f"{home}|{away}|{mode}|{h_rest}|{a_rest}|{h_pts_mean:.4f}|{a_pts_mean:.4f}|{sim_salt}"
        seed = int(hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[:8], 16)
        rng = np.random.default_rng(seed)
        rho = max(0.0, min(0.6, (std_dev ** 2 - MARGIN_SD_TARGET ** 2) / (std_dev ** 2 + MARGIN_SD_TARGET ** 2)))
        team_var = (std_dev ** 2) / (2.0 * (1.0 + rho))
        common = rng.normal(0.0, 1.0, simulations)
        h_ind = rng.normal(0.0, 1.0, simulations)
        a_ind = rng.normal(0.0, 1.0, simulations)
        scale = math.sqrt(team_var)
        h_reg = h_pts_mean + scale * (math.sqrt(rho) * common + math.sqrt(1 - rho) * h_ind)
        a_reg = a_pts_mean + scale * (math.sqrt(rho) * common + math.sqrt(1 - rho) * a_ind)

        h_sim_scores = np.maximum(0, np.rint(h_reg)).astype(int)
        a_sim_scores = np.maximum(0, np.rint(a_reg)).astype(int)
        total_scores = h_sim_scores + a_sim_scores

        emp_used = False
        if use_empirical and bet_choice != "HOME_ML":
            resid = self._empirical_residuals()
            if len(resid) >= EMPIRICAL_MIN_N:
                resid_c = resid - float(np.mean(resid))
                mean_total_emp = h_pts_mean + a_pts_mean
                draws = rng.choice(resid_c, size=simulations, replace=True)
                total_scores = np.rint(np.maximum(0.0, mean_total_emp + draws)).astype(int)
                emp_used = True

        # Ev Sahibi Kazanır (Moneyline) dağılımı (beraberlikler 50/50 dağıtılır)
        home_reg_wins = int(np.sum(h_sim_scores > a_sim_scores))
        away_reg_wins = int(np.sum(a_sim_scores > h_sim_scores))
        reg_ties = int(np.sum(h_sim_scores == a_sim_scores))
        p_home_ml = (home_reg_wins + 0.5 * reg_ties) / simulations
        p_away_ml = (away_reg_wins + 0.5 * reg_ties) / simulations
        proj_margin = float(np.mean(h_sim_scores - a_sim_scores))

        implied_prob = (1.0 / odds) * 100.0 if odds > 1.0 else 0.0
        novig_prob = None
        overround = None
        if opp_odds is not None and opp_odds > 1.0 and odds > 1.0:
            q_a = 1.0 / odds
            q_b = 1.0 / opp_odds
            novig_prob = q_a / (q_a + q_b) * 100.0
            overround = (q_a + q_b - 1.0) * 100.0

        if bet_choice == "HOME_ML":
            raw_cond_prob = p_home_ml
            p_push = 0.0
            decisive_prob = 1.0
        else:
            over_count = int(np.sum(total_scores > line))
            under_count = int(np.sum(total_scores < line))
            push_count = int(np.sum(total_scores == line))
            p_over = over_count / simulations
            p_under = under_count / simulations
            p_push = push_count / simulations
            decisive_prob = max(1e-12, 1.0 - p_push)
            raw_cond_prob = (p_over / decisive_prob) if bet_choice == "OVER" else (p_under / decisive_prob)

        # #4: opp_odds girildiyse logit uzayında no-vig piyasa olasılığıyla harmanla
        logit_blended = False
        if novig_prob is not None and NOVIG_BLEND_W > 0:
            blended_cond_prob = self._blend_prob_logit(raw_cond_prob, novig_prob / 100.0, NOVIG_BLEND_W)
            logit_blended = True
        else:
            blended_cond_prob = raw_cond_prob

        chosen_prob = blended_cond_prob * 100.0
        win_prob = blended_cond_prob * decisive_prob
        lose_prob = (1.0 - blended_cond_prob) * decisive_prob
        edge = chosen_prob - implied_prob
        ev_val = (win_prob * (odds - 1.0)) - lose_prob

        sim_avg = float(np.mean(total_scores))
        sorted_totals = np.sort(total_scores)
        ladder = 1.0 - np.searchsorted(sorted_totals, LADDER_ARR, side="right") / float(simulations)
        kelly_stake = 0.0
        if odds > 1.0 and decisive_prob > 0:
            kelly_fraction = ((blended_cond_prob * odds) - 1.0) / (odds - 1.0)
            kelly_stake = max(0.0, kelly_fraction * 100.0)

        return {
            "mode_desc": mode_desc,
            "h_pts_mean": h_pts_mean,
            "a_pts_mean": a_pts_mean,
            "exp_pace": exp_pace,
            "pace_adj": pace_adj,
            "sim_avg": sim_avg,
            "proj_margin": proj_margin,
            "home_win_pct": p_home_ml * 100.0,
            "away_win_pct": p_away_ml * 100.0,
            "true_prob": chosen_prob,
            "win_prob": win_prob * 100.0,
            "push_prob": p_push * 100.0,
            "implied_prob": implied_prob,
            "edge": edge,
            "ev_val": ev_val,
            "kelly_stake": kelly_stake,
            "win_frac": win_prob,
            "lose_frac": lose_prob,
            "push_frac": p_push,
            "decisive": decisive_prob,
            "novig_prob": novig_prob,
            "overround": overround,
            "ladder": ladder,
            "sd_used": std_dev,
            "raw_total_model": raw_total_model,
            "mean_total": h_pts_mean + a_pts_mean,
            "shrink_applied": shrink_applied,
            "k_effective": k_effective,
            "brake_applied": brake_applied,
            "logit_blended": logit_blended,
            "emp_used": emp_used
        }

    def _parse_optional_float(self, entry_widget):
        raw = entry_widget.get().strip().replace(",", ".")
        if raw == "":
            return None
        val = float(raw)
        if not math.isfinite(val):
            raise ValueError
        return val

    def _get_sd_override(self):
        try:
            v = self._parse_optional_float(self.sd_entry)
            return v if (v is not None and v > 0) else 0.0
        except ValueError:
            return 0.0

    def _run_all_modes(self, home, away, bet_choice, line, odds, h_rest, a_rest, market_total=None,
                       opp_odds=None, shrink_k=DEFAULT_SHRINK_K, sd_override=0.0, use_empirical=False):
        results = {}
        for m in ("split_season", "split_l10", "overall"):
            results[m] = self.run_single_mode_sim(
                home, away, bet_choice, line, odds, m, h_rest, a_rest, sim_salt=0,
                market_total=market_total, opp_odds=opp_odds, shrink_k=shrink_k,
                sd_override=sd_override, use_empirical=use_empirical
            )
        results["ensemble"] = self._build_ensemble(results, odds, h_rest, a_rest)
        return results

    def _build_ensemble(self, results, odds, h_rest, a_rest):
        w = ENSEMBLE_WEIGHTS
        avg_keys = (
            "h_pts_mean", "a_pts_mean", "exp_pace", "pace_adj", "sim_avg", "proj_margin", "home_win_pct", "away_win_pct",
            "true_prob", "win_prob", "push_prob", "ev_val", "win_frac", "lose_frac", "push_frac", "decisive",
            "raw_total_model", "mean_total", "sd_used"
        )
        ens = {k: sum(w[m] * results[m][k] for m in w) for k in avg_keys}
        base = results["overall"]
        ens["implied_prob"] = base["implied_prob"]
        ens["novig_prob"] = base["novig_prob"]
        ens["overround"] = base["overround"]
        ens["edge"] = ens["true_prob"] - ens["implied_prob"]
        ens["ladder"] = sum(w[m] * results[m]["ladder"] for m in w)
        ens["shrink_applied"] = base["shrink_applied"]
        ens["k_effective"] = base["k_effective"]
        ens["brake_applied"] = base["brake_applied"]
        ens["logit_blended"] = base["logit_blended"]
        ens["emp_used"] = base["emp_used"]
        kelly = 0.0
        if odds > 1.0 and ens["decisive"] > 0:
            p_sel = ens["win_frac"] / ens["decisive"]
            kelly = max(0.0, ((p_sel * odds) - 1.0) / (odds - 1.0) * 100.0)
        ens["kelly_stake"] = kelly
        ens["mode_desc"] = (
            f"Ensemble {int(w['split_season'] * 100)}/{int(w['split_l10'] * 100)}/{int(w['overall'] * 100)} "
            f"(Rest:{h_rest}v{a_rest})"
        )
        return ens

    def calculate(self):
        home = self.home_var.get()
        away = self.away_var.get()
        bet_choice = self.bet_type_var.get()
        h_rest = self._parse_rest_days(self.h_rest_var.get())
        a_rest = self._parse_rest_days(self.a_rest_var.get())

        if home == away:
            messagebox.showerror("Error", "Home and Away teams cannot be the same!")
            return

        try:
            odds = float(self.odds_entry.get().strip().replace(",", "."))
            if not math.isfinite(odds) or odds <= 1.0:
                raise ValueError
            if bet_choice == "HOME_ML":
                line = 0.0
            else:
                line = float(self.line_entry.get().strip().replace(",", "."))
                if not math.isfinite(line):
                    raise ValueError
            market_total = self._parse_optional_float(self.market_total_entry)
            if market_total is not None and market_total <= 0:
                raise ValueError
            opp_odds = self._parse_optional_float(self.opp_odds_entry)
            if opp_odds is not None and opp_odds <= 1.0:
                raise ValueError
            shrink_k = self._parse_optional_float(self.shrink_entry)
            if shrink_k is None:
                shrink_k = DEFAULT_SHRINK_K
            if shrink_k < 0 or shrink_k > 1:
                raise ValueError
            sd_override = self._parse_optional_float(self.sd_entry)
            if sd_override is None:
                sd_override = 0.0
            if sd_override < 0:
                raise ValueError
            q_thr = self._parse_optional_float(self.q_thr_entry)
            q_thr = QUARTER_THRESHOLD if q_thr is None else int(round(q_thr))
            if q_thr < 20 or q_thr > 120:
                raise ValueError
            q_skip = self._parse_optional_float(self.q_skip_entry)
            q_skip = QUARTER_SKIP_P_DEFAULT if q_skip is None else q_skip
            if q_skip < 0 or q_skip > 100:
                raise ValueError
        except ValueError:
            messagebox.showerror("Error", "Line/odds ve gelişmiş alanlara geçerli sayılar girin!\n(oran > 1, k 0-1 arası, SD >= 0)")
            return

        self.sim_counter += 1
        active_mode = self.mode_var.get()
        notes = []

        use_emp = bool(self.empirical_var.get())
        if use_emp and bet_choice != "HOME_ML" and len(self._empirical_residuals()) < EMPIRICAL_MIN_N:
            notes.append(f"[i] Deneysel kuyruk kapalı: en az {EMPIRICAL_MIN_N} sonuçlu bahis gerekiyor.")
            use_emp = False
        if bet_choice != "HOME_ML" and market_total is None:
            notes.append("[i] Piyasa ana toplamı girilmedi: model piyasaya çekilmiyor (ham model).")

        results_by_mode = self._run_all_modes(
            home, away, bet_choice, line, odds, h_rest, a_rest, market_total=market_total,
            opp_odds=opp_odds, shrink_k=shrink_k, sd_override=sd_override, use_empirical=use_emp
        )
        primary = results_by_mode[active_mode]
        risk = self.compute_risk_flags(home, away, h_rest, a_rest) if bet_choice != "HOME_ML" else None

        mode_keys = ("split_season", "split_l10", "overall")
        all_agree = all(results_by_mode[m]["ev_val"] > 0 for m in mode_keys)

        self.last_sim_data = {
            "match": f"{home} vs {away}",
            "bet_type": bet_choice,
            "line": line,
            "odds": odds,
            "active_mode": active_mode,
            "h_rest": h_rest,
            "a_rest": a_rest,
            "market_total": market_total,
            "sd_used": round(primary["sd_used"], 2),
            "raw_total_model": round(primary["raw_total_model"], 2) if (bet_choice != "HOME_ML" and primary["shrink_applied"]) else None,
            "shrink_k": primary["k_effective"] if (bet_choice != "HOME_ML" and primary["shrink_applied"]) else None,
            "raw_gap": round(primary["raw_total_model"] - market_total, 2) if (bet_choice != "HOME_ML" and primary["shrink_applied"]) else None,
            "prob_gap": round(primary["true_prob"] - primary["novig_prob"], 2) if primary["novig_prob"] is not None else None,
            "proj_total": round(primary["sim_avg"], 2),
            "proj_margin": round(primary["proj_margin"], 2),
            "true_prob": primary["true_prob"],
            "win_prob": primary.get("win_prob", primary["true_prob"]),
            "push_prob": primary.get("push_prob", 0.0),
            "implied_prob": primary["implied_prob"],
            "edge": primary["edge"],
            "ev": primary["ev_val"] * 100,
            "kelly": primary["kelly_stake"],
            "all_modes_probs": {
                "split_season": round(results_by_mode["split_season"]["true_prob"], 2),
                "split_l10": round(results_by_mode["split_l10"]["true_prob"], 2),
                "overall": round(results_by_mode["overall"]["true_prob"], 2),
                "ensemble": round(results_by_mode["ensemble"]["true_prob"], 2),
                "proj_season": round(results_by_mode["split_season"]["sim_avg"], 1),
                "proj_l10": round(results_by_mode["split_l10"]["sim_avg"], 1),
                "proj_overall": round(results_by_mode["overall"]["sim_avg"], 1),
                "proj_ensemble": round(results_by_mode["ensemble"]["sim_avg"], 1),
                "margin_season": round(results_by_mode["split_season"]["proj_margin"], 1),
                "margin_l10": round(results_by_mode["split_l10"]["proj_margin"], 1),
                "margin_overall": round(results_by_mode["overall"]["proj_margin"], 1),
                "margin_ensemble": round(results_by_mode["ensemble"]["proj_margin"], 1)
            }
        }
        if risk is not None:
            self.last_sim_data["risk_score"] = risk["score"]
            self.last_sim_data["risk_level"] = risk["level"]
            self.last_sim_data["risk_codes"] = risk["codes"]
            try:
                self._log_market_total(home, away, market_total)
            except Exception:
                pass
        self.place_bet_btn.config(state=tk.NORMAL)

        s_res = results_by_mode["split_season"]
        l10_res = results_by_mode["split_l10"]
        ovr_res = results_by_mode["overall"]
        ens_res = results_by_mode["ensemble"]

        if bet_choice == "HOME_ML":
            target_header = f"Target Choice         : HOME ML ({home} Win) @ Odds {odds}"
            prob_line_1 = f"Home Win True Prob    : %{primary['true_prob']:.2f} (Implied: %{primary['implied_prob']:.2f})"
            prob_line_2 = f"Away Win Prob         : %{primary['away_win_pct']:.2f} | Proj Margin: {primary['proj_margin']:+.1f} Pts"
            comp_header = f"ALL MODES HOME WIN TRUE PROBABILITY ({home} ML):"
            fmt = lambda r: f"%{r['true_prob']:.2f}  | Margin: {r['proj_margin']:+.1f} | Edge: {r['edge']:+.1f}%"
            shrink_txt = ""
        else:
            target_header = f"Target Choice         : {bet_choice} @ Line {line} (Odds: {odds})"
            prob_line_1 = f"Conditional Win Prob  : %{primary['true_prob']:.2f} (Implied: %{primary['implied_prob']:.2f})"
            prob_line_2 = f"Unconditional Win     : %{primary.get('win_prob', primary['true_prob']):.2f} | Push: %{primary.get('push_prob', 0.0):.2f} | Home Win: %{primary['home_win_pct']:.1f}%"
            comp_header = f"ALL MODES TRUE PROBABILITY COMPARISON ({bet_choice} {line}):"
            fmt = lambda r: f"%{r['true_prob']:.2f}  | Proj: {r['sim_avg']:.1f} | Edge: {r['edge']:+.1f}%"
            if primary["shrink_applied"]:
                brake_tag = " [OTOMATİK FREN: 7+ puan sapma]" if primary.get("brake_applied") else ""
                shrink_txt = (f"Shrink     : Ham model {primary['raw_total_model']:.1f} -> piyasa {market_total:.1f} ile k={primary['k_effective']:.2f} "
                              f"-> {primary['mean_total']:.1f}{brake_tag}\n")
            else:
                shrink_txt = ""

        pace_txt = ""
        if bet_choice != "HOME_ML" and PACE_SLOPE:
            pace_txt = f"Tempo düz. : {primary['pace_adj']:+.1f} puan (eğim {PACE_SLOPE:g}/tempo birimi, tavan +/-{PACE_ADJ_CAP:g})\n"
        comp_1 = f"1. Full Season Splits : {fmt(s_res)}"
        comp_2 = f"2. Last 10 Splits     : {fmt(l10_res)}"
        comp_3 = f"3. Overall (L10 + H-A): {fmt(ovr_res)}"
        comp_4 = f"4. ENSEMBLE 40/30/30  : {fmt(ens_res)}"

        tail_txt = " | Kuyruk: deneysel" if primary["emp_used"] else " | Kuyruk: normal"
        res_str = (
            f"Run #{self.sim_counter} | Active Mode: {primary['mode_desc']}\n"
            f"Matchup    : {home} ({primary['h_pts_mean']:.1f}) vs {away} ({primary['a_pts_mean']:.1f})\n"
            f"Exp Pace   : {primary['exp_pace']:.2f} | Proj Total: {primary['sim_avg']:.2f} Pts | Margin: {primary['proj_margin']:+.1f}\n"
            f"Toplam SD  : {primary['sd_used']:.1f}{tail_txt}\n"
            f"{pace_txt}"
            f"{shrink_txt}"
            f"-----------------------------------------------------------\n"
            f"{target_header}\n"
            f"{prob_line_1}\n"
            f"{prob_line_2}\n"
        )

        if bet_choice != "HOME_ML":
            res_str += self._format_quarter_panel(primary["mean_total"], primary["sd_used"], q_thr, skip_p=q_skip)

        gap_warn = ""
        if primary["novig_prob"] is not None:
            gap = primary["true_prob"] - primary["novig_prob"]
            blend_tag = f" [Logit %{int(NOVIG_BLEND_W * 100)} harmanlı]" if primary.get("logit_blended") else ""
            res_str += (f"Piyasa (vig'siz): %{primary['novig_prob']:.2f} | Vig: %{primary['overround']:.1f} | "
                        f"Model-Piyasa farkı: {gap:+.1f} puan{blend_tag}\n")
            if gap > MAX_MODEL_MARKET_GAP:
                gap_warn = ("[!] Model piyasadan çok daha iyimser: bu fark çoğunlukla edge değil, model hatasıdır. "
                            "Shrink k'yı düşürmeyi / SD'yi kontrol etmeyi düşün.\n")

        res_str += f"Edge (Value Spread)   : {primary['edge']:+.2f}% | EV: {primary['ev_val']*100:+.2f}%\n"

        if primary["ev_val"] > 0 and all_agree and primary["edge"] >= MIN_EDGE_PCT:
            res_str += (f"[+] SİNYAL: 3 mod da pozitif EV, edge >= %{MIN_EDGE_PCT:.0f} | "
                        f"Full Kelly: %{primary['kelly_stake']:.2f} (1/4 Kelly: %{primary['kelly_stake']*0.25:.2f})\n")
        elif primary["ev_val"] > 0:
            reason = "modeller hemfikir değil" if not all_agree else f"edge < %{MIN_EDGE_PCT:.0f}"
            res_str += f"[~] ZAYIF / KARARSIZ: EV pozitif ama {reason} -> pas geç.\n"
        else:
            res_str += "[-] NO VALUE: Odds do not justify the risk.\n"

        if gap_warn:
            res_str += gap_warn
        for n in notes:
            res_str += n + "\n"

        if risk is not None:
            res_str += self._format_risk_panel(risk, bet_choice)

        res_str += (
            f"-----------------------------------------------------------\n"
            f"{comp_header}\n"
            f"{comp_1}\n"
            f"{comp_2}\n"
            f"{comp_3}\n"
            f"{comp_4}"
        )

        self.result_text.config(state=tk.NORMAL)
        self.result_text.delete("1.0", tk.END)
        self.result_text.insert(tk.END, res_str)
        self.result_text.config(state=tk.DISABLED)

    # ================== RİSK PANELİ + MAÇ LOGU (v7.5) ==================
    RISK_SHORT = {
        "slow": "YAVAŞ-YAVAŞ", "slow1": "YAVAŞ TAKIM", "def": "DEF-DEF",
        "b2b_h": "B2B-EV", "b2b_a": "B2B-DEP", "heat_h": "3P SICAK-EV", "heat_a": "3P SICAK-DEP",
        "agg_h": "AGRESİF HÜCUM-EV", "agg_a": "AGRESİF HÜCUM-DEP",
    }
    RISK_GROUPS = (
        ("Tempo (yavaş)", ("slow", "slow1")),
        ("Savunma (ikisi de top-%d)" % RISK_DEF_TOP_N, ("def",)),
        ("B2B (ev veya dep.)", ("b2b_h", "b2b_a")),
        ("3P sıcak (regresyon)", ("heat_h", "heat_a")),
        ("Agresif hücum (ev veya dep.)", ("agg_h", "agg_a")),
    )

    def _risk_short(self, code):
        return self.RISK_SHORT.get(code, code)

    def _stat_of(self, team, key, l10=False):
        src = self.overall_stats_l10 if l10 else self.overall_stats
        d = src.get(team) or DEFAULT_OVERALL_STATS.get(team) or {}
        return d.get(key)

    def compute_risk_flags(self, home, away, h_rest, a_rest):
        """Üst bahisleri için düşük skor (kuraklık) risk bayrakları. Eşikler başlangıç değeridir;
        hangi bayrağın gerçekten işe yaradığını Maç Logu > Analiz gösterir."""
        flags = []
        pace_info = None
        slow_pair = False
        style = None
        try:
            stats = self.overall_stats
            paces = [float(v["pace"]) for v in stats.values() if isinstance(v, dict) and v.get("pace") is not None]
            avg_pace = (sum(paces) / len(paces)) if paces else None
            hp, ap = self._stat_of(home, "pace"), self._stat_of(away, "pace")
            if avg_pace is not None and hp is not None and ap is not None:
                hp, ap = float(hp), float(ap)
                pace_info = (hp, ap, avg_pace)
                if hp < avg_pace and ap < avg_pace:
                    slow_pair = True
                    flags.append({"code": "slow", "pts": 2,
                                  "text": f"Tempo: iki takım da lig ortalamasının altında ({hp:.1f} / {ap:.1f}, lig {avg_pace:.1f})"})
                elif min(hp, ap) < avg_pace - 1.5:
                    flags.append({"code": "slow1", "pts": 1,
                                  "text": f"Tempo: bir takım çok yavaş ({min(hp, ap):.1f}, lig {avg_pace:.1f})"})

            defs = sorted((float(v["def"]), t) for t, v in stats.items() if isinstance(v, dict) and v.get("def") is not None)
            rank = {t: i + 1 for i, (_, t) in enumerate(defs)}
            hr, ar = rank.get(home), rank.get(away)
            if hr and ar and hr <= RISK_DEF_TOP_N and ar <= RISK_DEF_TOP_N:
                flags.append({"code": "def", "pts": 1,
                              "text": f"Savunma: iki takım da ilk {RISK_DEF_TOP_N}'te (ev #{hr}, dep #{ar})"})

            if a_rest <= 0:
                flags.append({"code": "b2b_a", "pts": 1, "text": f"Yorgunluk: deplasman takımı back-to-back ({away})"})
            if h_rest <= 0:
                flags.append({"code": "b2b_h", "pts": 1, "text": f"Yorgunluk: ev sahibi back-to-back ({home})"})

            for side, team in (("h", home), ("a", away)):
                s_v = self._stat_of(team, "fg3_pct")
                l_v = self._stat_of(team, "fg3_pct", l10=True)
                if s_v is not None and l_v is not None:
                    heat = float(l_v) - float(s_v)
                    if heat >= RISK_3P_HEAT:
                        flags.append({"code": f"heat_{side}", "pts": 1,
                                      "text": f"3P şansı: {team} son 10'da sezonun {heat:+.1f} puan üstünde (regresyon riski)"})
        except Exception:
            pass
        try:
            style = self._style_pair(home, away, self.overall_stats, self.overall_stats)
            self._add_style_flags(flags, style, home, away)
        except Exception:
            style = None
        score = sum(f["pts"] for f in flags)
        level = "DÜŞÜK" if score <= 1 else ("ORTA" if score == 2 else "YÜKSEK")
        return {"flags": flags, "score": score, "level": level, "codes": [f["code"] for f in flags],
                "slow_pair": slow_pair, "pace_info": pace_info, "style": style}

    # ---------- Oyun stili + sinyal bayrakları (sezon / son 10 / son 10 ev-dep) ----------
    def _rank_of(self, ref, key, team, desc=True):
        vals = []
        for t, v in ref.items():
            if isinstance(v, dict) and v.get(key) is not None:
                try:
                    vals.append((float(v[key]), t))
                except (TypeError, ValueError):
                    pass
        if not vals:
            return (None, 0)
        vals.sort(key=lambda x: x[0], reverse=desc)
        for i, (_, t) in enumerate(vals):
            if t == team:
                return (i + 1, len(vals))
        return (None, len(vals))

    def _style_one(self, team, ref):
        off = self._rank_of(ref, "off", team, True)
        pace = self._rank_of(ref, "pace", team, True)
        dfn = self._rank_of(ref, "def", team, False)
        f3 = self._rank_of(ref, "fg3_rate", team, True)

        def top(r, n):
            return r[0] is not None and r[0] <= n

        def bottom(r, n):
            return r[0] is not None and r[0] > r[1] - n

        labels, agg = [], False
        if top(off, STYLE_AGG_TOP_N) and (top(pace, STYLE_AGG_TOP_N) or top(f3, STYLE_AGG_TOP_N)):
            agg = True
            labels.append("AGRESİF HÜCUM")
        elif top(off, STYLE_TOP_N):
            labels.append("GÜÇLÜ HÜCUM")
        if top(pace, STYLE_TOP_N):
            labels.append("HIZLI TEMPO")
        elif bottom(pace, STYLE_TOP_N):
            labels.append("YAVAŞ TEMPO")
        if top(f3, STYLE_TOP_N):
            labels.append("3P YOĞUN")
        if top(dfn, STYLE_TOP_N):
            labels.append("SAVUNMA ODAKLI")
        elif bottom(dfn, STYLE_TOP_N):
            labels.append("ZAYIF SAVUNMA")
        if not labels:
            labels.append("DENGELİ")

        def fmt(name, r):
            return f"{name} #{r[0]}" if r[0] is not None else f"{name} -"

        detail = f"{fmt('hücum', off)} | {fmt('tempo', pace)} | {fmt('savunma', dfn)} | {fmt('3P oranı', f3)}"
        return {"labels": labels, "agg": agg, "detail": detail}

    def _style_pair(self, home, away, h_ref, a_ref):
        return {"home": self._style_one(home, h_ref), "away": self._style_one(away, a_ref)}

    def _add_style_flags(self, flags, style, home, away):
        for side, team, key in (("h", home, "home"), ("a", away, "away")):
            s = style[key]
            if s["agg"]:
                flags.append({"code": f"agg_{side}", "pts": 0,
                              "text": f"Hücum: {team} agresif hücum ({s['detail']})"})

    def _style_text(self, style):
        if not style:
            return "  -"
        return (f"  Ev : {', '.join(style['home']['labels'])}  [{style['home']['detail']}]\n"
                f"  Dep: {', '.join(style['away']['labels'])}  [{style['away']['detail']}]")

    def _signal_flags(self, home, away, h_rest, a_rest, h_ref, a_ref, heat_pairs=()):
        """compute_risk_flags ile aynı mantık; ama ev/dep için ayrı istatistik tabloları kullanabilir
        (son 10 maç genel, ya da ev takımı için son 10 EV maçı / deplasman takımı için son 10 DEPLASMAN maçı)."""
        flags, pace_info, slow_pair = [], None, False
        try:
            def avg_pace(ref):
                v = [float(x["pace"]) for x in ref.values() if isinstance(x, dict) and x.get("pace") is not None]
                return sum(v) / len(v) if v else None

            avg_h, avg_a = avg_pace(h_ref), avg_pace(a_ref)
            hs = h_ref.get(home) or DEFAULT_OVERALL_STATS.get(home) or {}
            as_ = a_ref.get(away) or DEFAULT_OVERALL_STATS.get(away) or {}
            hp, ap = hs.get("pace"), as_.get("pace")
            if avg_h is not None and avg_a is not None and hp is not None and ap is not None:
                hp, ap = float(hp), float(ap)
                pace_info = (hp, ap, (avg_h + avg_a) / 2.0)
                if hp < avg_h and ap < avg_a:
                    slow_pair = True
                    flags.append({"code": "slow", "pts": 2,
                                  "text": f"Tempo: iki takım da ortalamanın altında ({hp:.1f} / {ap:.1f})"})
                elif min(hp - avg_h, ap - avg_a) < -1.5:
                    flags.append({"code": "slow1", "pts": 1,
                                  "text": f"Tempo: bir takım çok yavaş ({hp:.1f} / {ap:.1f})"})
            hr = self._rank_of(h_ref, "def", home, False)[0]
            ar = self._rank_of(a_ref, "def", away, False)[0]
            if hr and ar and hr <= RISK_DEF_TOP_N and ar <= RISK_DEF_TOP_N:
                flags.append({"code": "def", "pts": 1,
                              "text": f"Savunma: iki takım da ilk {RISK_DEF_TOP_N}'te (ev #{hr}, dep #{ar})"})
            if a_rest <= 0:
                flags.append({"code": "b2b_a", "pts": 1, "text": f"Yorgunluk: deplasman takımı back-to-back ({away})"})
            if h_rest <= 0:
                flags.append({"code": "b2b_h", "pts": 1, "text": f"Yorgunluk: ev sahibi back-to-back ({home})"})
            for side, team, l10d, seasd in heat_pairs:
                s_v = (seasd.get(team) or {}).get("fg3_pct")
                l_v = (l10d.get(team) or {}).get("fg3_pct")
                if s_v is not None and l_v is not None and float(l_v) - float(s_v) >= RISK_3P_HEAT:
                    flags.append({"code": f"heat_{side}", "pts": 1,
                                  "text": f"3P şansı: {team} son 10'da sezonun {float(l_v) - float(s_v):+.1f} puan üstünde"})
        except Exception:
            pass
        try:
            style = self._style_pair(home, away, h_ref, a_ref)
            self._add_style_flags(flags, style, home, away)
        except Exception:
            style = None
        score = sum(f["pts"] for f in flags)
        level = "DÜŞÜK" if score <= 1 else ("ORTA" if score == 2 else "YÜKSEK")
        return {"flags": flags, "score": score, "level": level, "codes": [f["code"] for f in flags],
                "slow_pair": slow_pair, "pace_info": pace_info, "style": style}

    def compute_flags_mode(self, home, away, h_rest, a_rest, mode="season"):
        """mode: 'season' (ana ekran), 'l10' (son 10 maç genel), 'split' (ev: son 10 ev maçı, dep: son 10 deplasman maçı)."""
        if mode == "season":
            return self.compute_risk_flags(home, away, h_rest, a_rest)
        if mode == "l10":
            o = self.overall_stats_l10
            return self._signal_flags(home, away, h_rest, a_rest, o, o,
                                      heat_pairs=(("h", home, o, self.overall_stats), ("a", away, o, self.overall_stats)))
        return self._signal_flags(home, away, h_rest, a_rest, self.home_stats_l10, self.road_stats_l10,
                                  heat_pairs=(("h", home, self.home_stats_l10, self.home_stats),
                                              ("a", away, self.road_stats_l10, self.road_stats)))

    def _flags_line(self, res):
        codes = ", ".join(self._risk_short(c) for c in res["codes"]) or "bayrak yok"
        pi = res.get("pace_info")
        t = f" | tempo ev {pi[0]:.1f} / dep {pi[1]:.1f}" if pi else ""
        return f"{res['level']} ({res['score']}) | {codes}{t}"

    def _flag_snapshot(self, home, away, h_rest, a_rest):
        """Üç bakış açısının (sezon / son 10 / son 10 ev-dep) bayrak ve stil özeti; loga kaydedilir."""
        out = {}
        try:
            season = self.compute_flags_mode(home, away, h_rest, a_rest, "season")
            l10 = self.compute_flags_mode(home, away, h_rest, a_rest, "l10")
            split = self.compute_flags_mode(home, away, h_rest, a_rest, "split")
            out["flags_season"] = self._flags_line(season)
            out["flags_l10"] = self._flags_line(l10)
            out["flags_split"] = self._flags_line(split)
            out["l10_level"], out["l10_score"], out["l10_codes"] = l10["level"], l10["score"], l10["codes"]
            out["split_level"], out["split_score"], out["split_codes"] = split["level"], split["score"], split["codes"]
            if season.get("style"):
                out["style_h"] = season["style"]["home"]["labels"]
                out["style_a"] = season["style"]["away"]["labels"]
                out["style_season"] = self._style_text(season["style"])
            if split.get("style"):
                out["style_split"] = self._style_text(split["style"])
                out["style_split_h"] = split["style"]["home"]["labels"]
                out["style_split_a"] = split["style"]["away"]["labels"]
            if l10.get("style"):
                out["style_l10"] = self._style_text(l10["style"])
        except Exception:
            pass
        return out

    def build_match_hover_text(self, home, away, h_rest, a_rest, snap=None, note=""):
        if not snap or not snap.get("flags_l10"):
            snap = self._flag_snapshot(home, away, h_rest, a_rest)
            if not note:
                note = "(güncel istatistikle hesaplandı)"
        lines = [f"{away} @ {home}"]
        if note:
            lines.append(note)
        lines += [
            "",
            "SEZON bayrağı (ana ekran)   : " + str(snap.get("flags_season", "-")),
            "SON 10 MAÇ sinyal bayrağı   : " + str(snap.get("flags_l10", "-")),
            "SON 10 EV/DEP bayrağı       : " + str(snap.get("flags_split", "-")),
            "   (ev takımı: son 10 EV maçı | deplasman takımı: son 10 DEPLASMAN maçı)",
            "",
            "OYUN STİLİ - SEZON:",
            f"  Home ({home}): " + ", ".join(snap.get("style_h", ["Belirsiz"])),
            f"  Away ({away}): " + ", ".join(snap.get("style_a", ["Belirsiz"])),
            "OYUN STİLİ - SON 10 (home ev / away deplasman):",
            f"  Home ({home} - son 10 EV): " + ", ".join(snap.get("style_split_h", ["Belirsiz"])),
            f"  Away ({away} - son 10 DEP): " + ", ".join(snap.get("style_split_a", ["Belirsiz"])),
        ]
        return "\n".join(lines)

    def _slate_hover(self, iid):
        g = self.slate_games[int(iid)]
        return self.build_match_hover_text(g["home"], g["away"], g["h_rest"], g["a_rest"])

    def _entry_hover(self, e, thr=None):
        thr = DROUGHT_DROP if thr is None else thr
        snap = e if e.get("flags_l10") else None
        note = "(maç anında kaydedilen istatistik)" if snap else "(eski kayıt: güncel istatistikle hesaplandı)"
        txt = self.build_match_hover_text(e.get("home"), e.get("away"), e.get("h_rest", 1), e.get("a_rest", 1), snap=snap, note=note)
        r = self._result_of(e, thr)
        extra = ["", f"Tarih: {e.get('date', '-')} | Risk (kayıtlı): {e.get('risk_level', '-')} ({e.get('risk_score', 0)})"]
        if r["diff"] is not None:
            extra.append(f"SONUÇ: {r['status']} | gerçek {float(e['actual_total']):.1f} vs piyasa {float(e['market_total']):.1f} = {r['diff']:+.1f} ({r['side']})")
        else:
            extra.append(f"SONUÇ: {r['status']}")
        if e.get("p_any_q") is not None:
            extra.append(f"Çeyrek modülü: en az 1 çeyrek {e.get('q_thr', QUARTER_THRESHOLD)}+ olasılığı %{float(e['p_any_q']) * 100:.1f}")
        if e.get("actual_q"):
            extra.append("Gerçek çeyrekler: " + " / ".join(f"{q:.0f}" for q in e["actual_q"]))
        return txt + "\n" + "\n".join(extra)

    def _format_risk_panel(self, risk, bet_choice):
        out = ["-----------------------------------------------------------"]
        pi = risk.get("pace_info")
        if risk.get("slow_pair") and pi:
            hp, ap, lgp = pi
            if bet_choice == "UNDER":
                out.append(f"[!] TEMPO UYARISI - ALT ADAYI: iki takım da yavaş (ev {hp:.1f} / dep {ap:.1f}, lig {lgp:.1f})")
            else:
                out.append(f"[!] TEMPO UYARISI - ÜST İÇİN RİSK: iki takım da yavaş (ev {hp:.1f} / dep {ap:.1f}, lig {lgp:.1f})")
            out.append("    " + SLOW_PAIR_NOTE)
            out.append("    Tempo düzeltmesi modele uygulandı. Not: model-vs-gerçek ölçümü; piyasanın bunu zaten fiyatlayıp fiyatlamadığı doğrulanmadı.")
        elif pi:
            out.append(f"TEMPO: iki takım birden yavaş değil (ev {pi[0]:.1f} / dep {pi[1]:.1f}, lig {pi[2]:.1f}).")
        else:
            out.append("TEMPO: veri yok.")
        others = [f for f in risk["flags"] if f["code"] != "slow"]
        if others:
            for f in others:
                out.append(f"  - {f['text']}")
        if risk.get("style"):
            out.append("OYUN STİLİ (sezon):")
            out.append(self._style_text(risk["style"]))
        return "\n".join(out) + "\n"

    def _slow_pair_summary(self, games):
        lines = []
        for g in games or []:
            try:
                r = self.compute_risk_flags(g["home"], g["away"], g.get("h_rest", 1), g.get("a_rest", 1))
            except Exception:
                continue
            if r.get("slow_pair") and r.get("pace_info"):
                hp, ap, lgp = r["pace_info"]
                lines.append(f"  - {g['away']} @ {g['home']} (tempo {ap:.1f} / {hp:.1f}, lig {lgp:.1f})")
        if not lines:
            return "\n\nYavaş-yavaş (ALT adayı) maç yok."
        return "\n\n[!] YAVAŞ-YAVAŞ MAÇLAR (ALT adayı / ÜST için riskli):\n" + "\n".join(lines)

    # ---------- Çeyrek (4 çeyrekten en az biri 55+) modülü ----------
    def load_quarter_history(self):
        self.quarter_hist = []
        self.quarter_scan_through = None
        if os.path.exists(QUARTER_FILE):
            try:
                with open(QUARTER_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    raw = [g for g in data.get("games", []) if isinstance(g, dict) and len(g.get("q", [])) == 4]
                    self.quarter_hist = [g for g in raw if str(g.get("gid", "")).startswith("002")]
                    self.quarter_scan_through = data.get("scanned_through")
                    if len(self.quarter_hist) < len(raw):
                        self.save_quarter_history()      # playoff/play-in/hazırlık kayıtlarını dosyadan da temizle
            except Exception:
                pass

    def save_quarter_history(self):
        try:
            with open(QUARTER_FILE, "w", encoding="utf-8") as f:
                json.dump({"scanned_through": self.quarter_scan_through, "games": self.quarter_hist}, f, ensure_ascii=False)
        except Exception:
            pass

    def _quarter_add(self, gid, date_str, q4):
        if not str(gid).startswith("002"):      # 002=regular season; 001 hazırlık, 003 all-star, 004 playoff, 005 play-in, 006 NBA Cup finali
            return
        if any(g.get("gid") == gid for g in self.quarter_hist):
            return
        total = sum(q4)
        if not (150 <= total <= 330) or any(not (20 <= x <= 120) for x in q4):
            return
        self.quarter_hist.append({"gid": gid, "date": date_str, "q": [float(x) for x in q4]})

    def start_quarter_history_thread(self):
        if self.quarter_running:
            return
        if not NBA_API_AVAILABLE:
            messagebox.showerror("Çeyrek verisi", "nba_api yüklü değil (pip install nba_api).")
            return
        self.quarter_running = True
        self.quarter_btn.config(state=tk.DISABLED, text="ÇEYREK VERİSİ ÇEKİLİYOR... (birkaç dakika sürer)")
        threading.Thread(target=self._quarter_history_worker, daemon=True).start()

    def _quarter_history_worker(self):
        today = datetime.date.today()
        start = today - datetime.timedelta(days=QUARTER_BACKFILL_DAYS)
        if self.quarter_scan_through:
            try:
                prev = datetime.date.fromisoformat(self.quarter_scan_through)
                start = max(start, prev - datetime.timedelta(days=2))
            except ValueError:
                pass
        d, scanned, failed, errs = start, 0, False, 0
        ok_through = self.quarter_scan_through
        total_days = max(1, (today - start).days)
        while d < today:
            ds = d.strftime("%m/%d/%Y")
            try:
                self._fetch_final_totals(ds)
                if not failed:
                    ok_through = d.isoformat()
            except Exception:
                failed = True
                errs += 1
                if errs >= 8:
                    break
            scanned += 1
            if scanned % 20 == 0:
                msg = f"[Çeyrek verisi] {scanned}/{total_days} gün tarandı, {len(self.quarter_hist)} maç"
                self.root.after(0, lambda m=msg: self._append_log(m))
            time.sleep(1.5)
            d += datetime.timedelta(days=1)
        self.quarter_scan_through = ok_through
        self.save_quarter_history()
        self.root.after(0, lambda: self._quarter_history_done(errs))

    def _quarter_history_done(self, errs):
        self.quarter_running = False
        self.quarter_btn.config(state=tk.NORMAL, text="🏀 ÇEYREK VERİSİ ÇEK / GÜNCELLE (4 çeyrekten biri 55+ modülü için)")
        n = len(self.quarter_hist)
        note = f"[Çeyrek verisi] Bitti: {n} maç kayıtlı."
        if errs:
            note += f" {errs} günde hata oldu; tekrar basarsan eksik günlerden devam eder."
        if n < QUARTER_MIN_GAMES:
            note += f" (Modül için en az {QUARTER_MIN_GAMES} maç gerekir.)"
        self._append_log(note)

    def _total_error_shape(self):
        """Log'dan (gerçek toplam - model toplamı) hatalarının standartlaştırılmış şekli; yetersizse None."""
        errs = [float(e["actual_total"]) - float(e["model_total"]) for e in self.game_log
                if e.get("actual_total") is not None and e.get("model_total") is not None]
        key = len(errs)
        if self._shape_cache[0] == key:
            return self._shape_cache[1]
        z = None
        if key >= ERROR_SHAPE_MIN:
            a = np.array(errs, dtype=float)
            sd = float(a.std())
            if sd > 1e-6:
                z = (a - a.mean()) / sd
        self._shape_cache = (key, z)
        return z

    def quarter_any_probs(self, total_mean, total_sd, threshold=QUARTER_THRESHOLD, n_sim=100000):
        """G (maç toplamı) ~ tahmin; çeyrekler = pay*G + benzer toplamlı geçmiş maçlardan çekilen sapma vektörü.
        G'nin şekli log'da yeterli sonuç varsa gerçek hata şeklinden, yoksa normal dağılımdan gelir."""
        if len(self.quarter_hist) < QUARTER_MIN_GAMES:
            return None
        Q = np.array([g["q"] for g in self.quarter_hist], dtype=float)
        G_hist = Q.sum(axis=1)
        shares = Q.sum(axis=0) / G_hist.sum()
        order = np.argsort(G_hist)
        G_sorted = G_hist[order]
        resid_sorted = (Q - np.outer(G_hist, shares))[order]      # her satırın toplamı 0
        z_shape = self._total_error_shape()
        seed = int(hashlib.sha256(f"q2|{total_mean:.3f}|{total_sd:.3f}|{threshold}|{len(Q)}|{z_shape is not None}".encode()).hexdigest()[:8], 16)
        rng = np.random.default_rng(seed)
        if z_shape is not None:
            G = float(total_mean) + float(total_sd) * rng.choice(z_shape, n_sim)
        else:
            G = rng.normal(float(total_mean), float(total_sd), n_sim)
        n = len(Q)
        w = max(5, min(QUARTER_COND_HALFWIDTH, n // 4))
        pos = np.searchsorted(G_sorted, G)
        lo = np.clip(pos - w, 0, n - 2 * w)
        idx = lo + rng.integers(0, 2 * w, n_sim)
        sim = np.rint(G[:, None] * shares[None, :] + resid_sorted[idx])
        hit = sim >= threshold
        n_hit = hit.sum(axis=1)
        return {
            "n_games": int(n), "threshold": int(threshold),
            "per_q": [float(x) for x in hit.mean(axis=0)],
            "q_mean": [float(x) for x in sim.mean(axis=0)],
            "any": float((n_hit >= 1).mean()),
            "two_plus": float((n_hit >= 2).mean()),
            "exp_hits": float(n_hit.mean()),
            "shape_from_log": z_shape is not None,
        }

    def _format_quarter_panel(self, total_mean, total_sd, threshold, skip_p=QUARTER_SKIP_P_DEFAULT):
        line = "-----------------------------------------------------------\n"
        r = self.quarter_any_probs(float(total_mean), total_sd, threshold)
        if r is None:
            return (line + f"ÇEYREK {threshold}+: veri yetersiz ({len(self.quarter_hist)}/{QUARTER_MIN_GAMES} maç). "
                    "'ÇEYREK VERİSİ ÇEK / GÜNCELLE' butonuna bas.\n")
        pq = r["per_q"]
        p_any = r["any"] * 100.0
        out = (
            line
            + f">>> 4 ÇEYREKTEN EN AZ BİRİ {threshold}+ OLUR: %{p_any:.1f}   (olmaz: %{100 - p_any:.1f})\n"
        )
        if skip_p > 0:
            if p_any >= skip_p:
                out += f"    KARAR (eşik %{skip_p:.0f}): OYNANABİLİR - {threshold}+ çeyrek çıkmama riski %{100 - p_any:.1f}\n"
            else:
                out += f"    KARAR (eşik %{skip_p:.0f}): KAÇIN - {threshold}+ çeyrek çıkmama riski %{100 - p_any:.1f}\n"
        out += (
            f"    Çeyrek bazında {threshold}+: Q1 %{pq[0]*100:.0f} | Q2 %{pq[1]*100:.0f} | Q3 %{pq[2]*100:.0f} | Q4 %{pq[3]*100:.0f}\n"
            f"    En az 2 çeyrek: %{r['two_plus']*100:.1f} | Beklenen {threshold}+ çeyrek sayısı: {r['exp_hits']:.2f}\n"
            f"    Girdi: toplam {float(total_mean):.1f} (SD {total_sd:.1f}) | {r['n_games']} geçmiş maç, çeyrek sapması benzer toplamlı maçlardan | "
            f"toplam hata şekli: {'log' if r['shape_from_log'] else 'normal'}\n"
        )
        return out

    def _quarter_log_fields(self, ens):
        """Maç loguna yazılacak alanlar: model SD'si + çeyrek olasılıkları (sonradan doğrulama için)."""
        out = {"model_sd": round(ens["sd_used"], 2)}
        try:
            r = self.quarter_any_probs(ens["mean_total"], ens["sd_used"], QUARTER_THRESHOLD, n_sim=40000)
            if r:
                out["p_any_q"] = round(r["any"], 4)
                out["p_q"] = [round(x, 4) for x in r["per_q"]]
                out["q_thr"] = r["threshold"]
        except Exception:
            pass
        return out

    def analyze_quarter_text(self):
        out = ["ÇEYREK MODÜLÜ"]
        thr = QUARTER_THRESHOLD
        # 1) Geçmiş verideki gerçek tablo: maç toplamı seviyesine göre "hiç 55+ çeyrek yok" oranı
        if self.quarter_hist:
            Q = np.array([g["q"] for g in self.quarter_hist], dtype=float)
            G = Q.sum(axis=1)
            none55 = (Q.max(axis=1) < thr)
            out.append(f"\n[Geçmiş veri - yalnızca regular season] {len(Q)} maç | hiç çeyreği {thr}+ olmayan maç: {int(none55.sum())} (%{none55.mean()*100:.1f})")
            edges = [0, 205, 215, 225, 235, 245, 999]
            for lo, hi in zip(edges[:-1], edges[1:]):
                m = (G >= lo) & (G < hi)
                if m.sum() >= 5:
                    lab = f"<{hi}" if lo == 0 else (f"{lo}+" if hi == 999 else f"{lo}-{hi}")
                    out.append(f"  gerçek toplam {lab:>8}: {int(m.sum()):4d} maç | {thr}+ çeyrek hiç yok: {int(none55[m].sum()):3d} (%{none55[m].mean()*100:.1f})")
        # 2) Log doğrulama
        rows = [e for e in self.game_log if e.get("p_any_q") is not None and e.get("actual_q")]
        out.append("\n[Doğrulama] logdaki sonuçlanmış maçlar (ham model toplamından)")
        if len(rows) < 10:
            out.append(f"  Henüz yeterli kayıt yok ({len(rows)}). Slate çekildikçe olasılıklar loglanır; "
                       "Maç Logu > 'Sonuçları Otomatik Çek' ile sonuçlar dolar.")
        else:
            p = np.array([float(e["p_any_q"]) for e in rows])
            y = np.array([1.0 if any(q >= e.get("q_thr", thr) for q in e["actual_q"]) else 0.0 for e in rows])
            out.append(f"  {len(rows)} maç | tahmin ort. %{p.mean()*100:.1f} | gerçekleşen %{y.mean()*100:.1f} | "
                       f"Brier {float(np.mean((p - y) ** 2)):.4f} (sabit tahmin: {float(np.mean((y.mean() - y) ** 2)):.4f})")
            for lo, hi in ((0.0, 0.8), (0.8, 0.9), (0.9, 0.95), (0.95, 1.01)):
                m = (p >= lo) & (p < hi)
                if m.sum() >= 3:
                    out.append(f"    tahmin %{lo*100:.0f}-{min(hi, 1)*100:.0f}: n={int(m.sum())}  ort. tahmin %{p[m].mean()*100:.1f}  gerçek %{y[m].mean()*100:.1f}")
            # 3) Kaçın eşiği tablosu
            if len(rows) >= 30:
                out.append("\n[Kaçın eşiği seçimi] eşiğin altındaki maçlar elenirse:")
                out.append("  eşik | elenen | doğru elenen ('55+ yok') | yanlış elenen (iyi maç) | oynananlarda '55+ yok' oranı")
                for c in (0.70, 0.80, 0.85, 0.90, 0.95):
                    sk = p < c
                    pl = ~sk
                    caught = int(((y == 0) & sk).sum())
                    wrong = int(((y == 1) & sk).sum())
                    rate = f"%{(1 - y[pl]).mean()*100:.1f}" if pl.sum() else "-"
                    out.append(f"  %{c*100:.0f}  | {int(sk.sum()):5d}  | {caught:5d}                    | {wrong:5d}                   | {rate}")
        # 4) Toplam hatası
        errs = [float(e["actual_total"]) - float(e["model_total"]) for e in self.game_log
                if e.get("actual_total") is not None and e.get("model_total") is not None]
        out.append("\n[Toplam hatası] gerçek - ham model toplamı")
        if len(errs) >= 20:
            a = np.array(errs)
            out.append(f"  n={len(a)} | ort. sapma {a.mean():+.1f} | SD {a.std():.1f} | hata şekli log'dan: "
                       f"{'AKTİF' if len(a) >= ERROR_SHAPE_MIN else f'pasif ({len(a)}/{ERROR_SHAPE_MIN})'}")
        else:
            out.append(f"  Yetersiz ({len(errs)}).")
        return "\n".join(out)

    # ---------- Maç arşivi + KAZANDI/KAYBETTİ sonuçları ----------
    def _results_path(self, name):
        """Return a writable archive path in AppData, with temp-folder fallback."""
        for base in (RESULTS_DIR, os.path.join(tempfile.gettempdir(), "NBA Monte Carlo Pro", "results")):
            try:
                os.makedirs(base, exist_ok=True)
                probe = os.path.join(base, ".write_test")
                with open(probe, "w", encoding="utf-8") as f:
                    f.write("ok")
                os.remove(probe)
                return os.path.join(base, name)
            except Exception:
                continue
        if not getattr(self, "_results_warned", False):
            self._results_warned = True
            msg = "[Arşiv] AppData/temp arşiv klasörlerine yazılamadı; kayıtlar çalışma klasörüne yönlendiriliyor."
            print(msg)
            try:
                self._append_log(msg)
            except Exception:
                pass
        return name


    def load_archive(self):
        self.archive = {}
        legacy_results_path = r"C:\Users\Administrator\Desktop\results\nba_mac_arsivi.json"
        for path in (os.path.join(RESULTS_DIR, ARCHIVE_NAME), legacy_results_path, ARCHIVE_FILE):
            if os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, dict):
                        self.archive = data
                        break
                except Exception:
                    pass


    @staticmethod
    def _arch_key(e):
        return f"{e.get('date')}|{e.get('home')}|{e.get('away')}"

    def _archive_sync(self):
        """Maç logundaki her kaydı kalıcı arşive yazar. Arşiv hiçbir kaydı silmez; dolu bir alan
        loga sonradan boş (None) gelse bile arşivdeki değer korunur."""
        try:
            changed = False
            for e in self.game_log:
                k = self._arch_key(e)
                old = self.archive.get(k, {})
                new = dict(old)
                for kk, vv in e.items():
                    if vv is None and old.get(kk) is not None:
                        continue
                    new[kk] = copy.deepcopy(vv)
                if new != old:
                    self.archive[k] = new
                    changed = True
            path = self._results_path(ARCHIVE_NAME)
            if self.archive and (changed or not os.path.exists(path)):
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(self.archive, f, ensure_ascii=False, indent=1)
        except Exception as exc:
            print(f"Arşiv kayıt hatası: {exc}")

    def _result_of(self, e, thr=DROUGHT_DROP):
        """KAZANDI: gerçek toplam piyasanın en az thr puan altında bitti. Diğer her sonuç KAYBETTİ."""
        m, a = e.get("market_total"), e.get("actual_total")
        if a is None:
            return {"status": "BEKLİYOR", "diff": None, "side": None}
        if m is None:
            return {"status": "PİYASA YOK", "diff": None, "side": None}
        d = float(a) - float(m)
        side = "ALT" if d < 0 else ("ÜST" if d > 0 else "TAM")
        return {"status": "KAZANDI" if d <= -float(thr) else "KAYBETTİ", "diff": d, "side": side}

    def summarize_results(self, entries, thr=DROUGHT_DROP):
        done, pending, no_market = [], 0, 0
        for e in entries:
            r = self._result_of(e, thr)
            if r["status"] in ("KAZANDI", "KAYBETTİ"):
                done.append((e, r))
            elif r["status"] == "BEKLİYOR":
                pending += 1
            else:
                no_market += 1

        def agg(items):
            n = len(items)
            w = sum(1 for _, r in items if r["status"] == "KAZANDI")
            return {"n": n, "win": w, "loss": n - w, "pct": (w / n * 100.0) if n else None,
                    "alt": sum(1 for _, r in items if r["side"] == "ALT"),
                    "ust": sum(1 for _, r in items if r["side"] == "ÜST")}

        by_level = {lvl: agg([x for x in done if x[0].get("risk_level") == lvl]) for lvl in ("DÜŞÜK", "ORTA", "YÜKSEK")}
        by_group = {}
        for label, codes in self.RISK_GROUPS:
            by_group[label] = agg([x for x in done if any(c in (x[0].get("risk_codes") or []) for c in codes)])
        by_l10 = {lvl: agg([x for x in done if x[0].get("l10_level") == lvl]) for lvl in ("DÜŞÜK", "ORTA", "YÜKSEK")}
        by_split = {lvl: agg([x for x in done if x[0].get("split_level") == lvl]) for lvl in ("DÜŞÜK", "ORTA", "YÜKSEK")}
        return {"all": agg(done), "by_level": by_level, "by_group": by_group, "by_l10": by_l10,
                "by_split": by_split, "pending": pending, "no_market": no_market}

    def _summary_text(self, s, thr=DROUGHT_DROP):
        def pct(x):
            return f"%{x:.0f}" if x is not None else "-"

        def row(label, a):
            return f"  {label:<34} n={a['n']:<4d} KAZANDI {a['win']:<4d} KAYBETTİ {a['loss']:<4d} {pct(a['pct']):>5}   ALT {a['alt']:<4d} ÜST {a['ust']:<4d}"

        a = s["all"]
        lines = [
            f"BİTEN (piyasa + gerçek skoru olan): {a['n']} | KAZANDI {a['win']} ({pct(a['pct'])}) | KAYBETTİ {a['loss']} | "
            f"ALT bitti {a['alt']} / ÜST bitti {a['ust']} | bekleyen {s['pending']} | piyasa girilmemiş {s['no_market']}",
            f"KAZANDI = gerçek toplam piyasanın en az {float(thr):.0f} puan altında bitti; diğer her sonuç KAYBETTİ.",
            "Yüksek risk seviyesinde KAZANDI oranı yüksek, düşük risk seviyesinde düşük çıkıyorsa bot ayırt edebiliyor demektir.",
            "",
            "RİSK SEVİYESİNE GÖRE (sezon bayrağı, loglandığı andaki):",
        ]
        for lvl in ("DÜŞÜK", "ORTA", "YÜKSEK"):
            lines.append(row(lvl, s["by_level"][lvl]))
        if any(s["by_l10"][l]["n"] for l in s["by_l10"]):
            lines.append("SON 10 MAÇ sinyaline göre (yeni kayıtlarda):")
            for lvl in ("DÜŞÜK", "ORTA", "YÜKSEK"):
                lines.append(row(lvl, s["by_l10"][lvl]))
        if any(s["by_split"][l]["n"] for l in s["by_split"]):
            lines.append("SON 10 EV/DEP sinyaline göre (yeni kayıtlarda):")
            for lvl in ("DÜŞÜK", "ORTA", "YÜKSEK"):
                lines.append(row(lvl, s["by_split"][lvl]))
        lines.append("BAYRAĞA GÖRE (bayrağı olan maçlar):")
        for label, ag in s["by_group"].items():
            lines.append(row(label, ag))
        return "\n".join(lines)

    ARCHIVE_COLS = ("Tarih", "Maç", "Model", "Piyasa", "Gerçek", "Fark", "Alt/Üst", "Sonuç", "Risk",
                    "Bayraklar (sezon)", "Son 10", "Son 10 Ev/Dep", "Stil (Ev | Dep)")

    def _archive_row(self, e, thr):
        r = self._result_of(e, thr)
        m, a, mod = e.get("market_total"), e.get("actual_total"), e.get("model_total")
        flags = ", ".join(self._risk_short(c) for c in (e.get("risk_codes") or [])) or "-"

        def lv(level, codes):
            if not level:
                return "-"
            return f"{level} ({', '.join(self._risk_short(c) for c in (codes or [])) or '-'})"

        sh, sa = e.get("style_h"), e.get("style_a")
        style = f"{'/'.join(sh)} | {'/'.join(sa)}" if sh and sa else "-"
        return (e.get("date", ""), f"{e.get('away')} @ {e.get('home')}",
                f"{mod:.1f}" if mod is not None else "-", f"{m:.1f}" if m is not None else "-",
                f"{a:.1f}" if a is not None else "-", f"{r['diff']:+.1f}" if r["diff"] is not None else "-",
                r["side"] or "-", r["status"], f"{e.get('risk_level', '-')} ({e.get('risk_score', 0)})", flags,
                lv(e.get("l10_level"), e.get("l10_codes")), lv(e.get("split_level"), e.get("split_codes")), style)

    def _export_archive_csv(self, entries, thr):
        name = self._results_path(f"nba_mac_arsivi_{datetime.datetime.now():%Y%m%d_%H%M}.csv")
        extra = ("flags_season", "flags_l10", "flags_split", "p_any_q")
        with open(name, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(list(self.ARCHIVE_COLS) + list(extra))
            for e in entries:
                row = list(self._archive_row(e, thr))
                for k in extra:
                    v = e.get(k)
                    row.append(", ".join(v) if isinstance(v, list) else ("" if v is None else v))
                w.writerow(row)
        return os.path.abspath(name)

    # ---------- Günlük maç logu ----------
    def load_game_log(self):
        self.game_log = []
        if os.path.exists(GAME_LOG_FILE):
            try:
                with open(GAME_LOG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    self.game_log = data
            except Exception:
                pass

    def save_game_log(self):
        try:
            with open(GAME_LOG_FILE, "w", encoding="utf-8") as f:
                json.dump(self.game_log, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"Maç logu kayıt hatası: {e}")
        self._archive_sync()

    @staticmethod
    def _game_key(e):
        return (e.get("date"), e.get("home"), e.get("away"))

    def _start_game_logging(self, date_str, games):
        if not games:
            return
        threading.Thread(target=self._game_log_worker, args=(date_str, list(games)), daemon=True).start()

    def _game_log_worker(self, date_str, games):
        existing = {self._game_key(e) for e in list(self.game_log)}
        entries = []
        for g in games:
            game_date = g.get("game_date", date_str)
            if (game_date, g["home"], g["away"]) in existing:
                continue
            try:
                res = self._run_all_modes(
                    g["home"], g["away"], "OVER", 220.5, 1.90, g["h_rest"], g["a_rest"],
                    market_total=None, opp_odds=None, shrink_k=DEFAULT_SHRINK_K,
                    sd_override=0.0, use_empirical=False
                )
                risk = self.compute_risk_flags(g["home"], g["away"], g["h_rest"], g["a_rest"])
                entries.append({
                    "date": game_date, "home": g["home"], "away": g["away"],
                    "h_rest": g["h_rest"], "a_rest": g["a_rest"],
                    "model_total": round(res["ensemble"]["sim_avg"], 2),
                    "pace_adj": round(res["ensemble"].get("pace_adj", 0.0), 2),
                    "model_season": round(res["split_season"]["sim_avg"], 2),
                    "model_l10": round(res["split_l10"]["sim_avg"], 2),
                    "model_overall": round(res["overall"]["sim_avg"], 2),
                    **self._quarter_log_fields(res["ensemble"]),
                    **self._flag_snapshot(g["home"], g["away"], g["h_rest"], g["a_rest"]),
                    "risk_score": risk["score"], "risk_level": risk["level"], "risk_codes": risk["codes"],
                    "market_total": None, "actual_total": None,
                })
            except Exception:
                continue
        if entries:
            self.root.after(0, lambda e=entries: self._merge_game_log(e))

    def _merge_game_log(self, entries):
        have = {self._game_key(e) for e in self.game_log}
        for e in entries:
            if self._game_key(e) not in have:
                self.game_log.append(e)
        self.save_game_log()

    def _log_market_total(self, home, away, market_total):
        """Ana ekrana girilen piyasa ana toplamını, bu maçın (sonuçlanmamış) log kaydına yazar."""
        if market_total is None:
            return
        cands = [e for e in self.game_log if e.get("home") == home and e.get("away") == away and e.get("actual_total") is None]
        if not cands:
            return
        e = cands[-1]
        if e.get("market_total") != float(market_total):
            e["market_total"] = float(market_total)
            self.save_game_log()

    def _fetch_final_totals(self, date_str):
        """ScoreboardV2'den biten maçların toplam skorunu çeker: {(ev, dep): toplam}."""
        sb = self._call_nba_with_retry(
            f"ScoreboardV2 ({date_str})",
            lambda: scoreboardv2.ScoreboardV2(game_date=date_str, timeout=30).get_normalized_dict()
        )
        headers = sb.get("GameHeader") or []
        lines = sb.get("LineScore") or []
        pts = {}
        qpts = {}
        lookup = {int(k): v for k, v in self.team_id_to_name.items()}
        for r in lines:
            gid, tid, p = r.get("GAME_ID"), r.get("TEAM_ID"), r.get("PTS")
            if tid is not None:
                full = f"{str(r.get('TEAM_CITY_NAME', '')).strip()} {str(r.get('TEAM_NICKNAME', '')).strip()}".strip()
                if full in self.EXPECTED_NBA_TEAMS:
                    lookup[int(tid)] = full
            if gid is None or tid is None or p is None:
                continue
            pts[(gid, int(tid))] = float(p)
            try:
                qv = [r.get(f"PTS_QTR{i}") for i in (1, 2, 3, 4)]
                if all(v is not None for v in qv):
                    qpts[(gid, int(tid))] = [float(v) for v in qv]
            except (TypeError, ValueError):
                pass
        out = {}
        for gh in headers:
            status = gh.get("GAME_STATUS_ID")
            if status is not None and int(status) != 3:
                continue
            gid, h_id, a_id = gh.get("GAME_ID"), gh.get("HOME_TEAM_ID"), gh.get("VISITOR_TEAM_ID")
            if h_id is None or a_id is None:
                continue
            hp, ap = pts.get((gid, int(h_id))), pts.get((gid, int(a_id)))
            hq, aq = qpts.get((gid, int(h_id))), qpts.get((gid, int(a_id)))
            qsum = [hq[i] + aq[i] for i in range(4)] if (hq and aq) else None
            if qsum:
                self._quarter_add(str(gid), date_str, qsum)
            h_name, a_name = lookup.get(int(h_id)), lookup.get(int(a_id))
            if hp is None or ap is None or not h_name or not a_name:
                continue
            out[(h_name, a_name)] = hp + ap
            if qsum:
                self._quarter_sink[(date_str, h_name, a_name)] = qsum
        self.save_quarter_history()
        return out

    def analyze_game_log_text(self):
        rows = []
        for e in self.game_log:
            try:
                m, a = e.get("market_total"), e.get("actual_total")
                if m is None or a is None:
                    continue
                mod = e.get("model_total")
                rows.append({
                    "m": float(m), "a": float(a),
                    "mod": float(mod) if mod is not None else None,
                    "codes": e.get("risk_codes") or [], "lvl": e.get("risk_level"),
                })
            except (TypeError, ValueError):
                continue

        lines = [f"Kayıtlı maç: {len(self.game_log)} | Piyasa toplamı + gerçek skoru olan: {len(rows)}"]
        lines.append("")
        lines.append(self._summary_text(self.summarize_results(self.game_log, DROUGHT_DROP), DROUGHT_DROP))
        if len(rows) < 8:
            lines.append("")
            lines.append("Analiz için henüz çok az veri var. Maçlara piyasa toplamı gir (ana ekranda hesaplayınca otomatik yazılır)")
            lines.append("ve maçlar bitince 'Sonuçları Otomatik Çek'e bas. Güvenilir sonuç için en az 150-300 maç gerekir.")
            return "\n".join(lines)
        if len(rows) < 30:
            lines.append("[!] n < 30: aşağıdaki oranlar çoğunlukla şans. Sadece veri biriktiğini kontrol et, karar verme.")
        elif len(rows) < 150:
            lines.append("[~] n < 150: eğilimleri gösterir ama bayrak kararı için erken.")

        res = np.array([r["a"] - r["m"] for r in rows])
        drought = res <= -DROUGHT_DROP
        exp_p = 0.5 * (1.0 + math.erf(-DROUGHT_DROP / (DEFAULT_TOTAL_SD * math.sqrt(2.0))))
        lines.append("")
        lines.append(f"Gerçek - Piyasa: ort {res.mean():+.1f} | SD {res.std(ddof=1):.1f} | %5 kuyruk {np.percentile(res, 5):+.1f} | %10 kuyruk {np.percentile(res, 10):+.1f}")
        lines.append(f"Kuraklık (gerçek <= piyasa - {DROUGHT_DROP:.0f}): %{drought.mean() * 100:.1f} ({int(drought.sum())}/{len(rows)}) | SD {DEFAULT_TOTAL_SD:.0f} ile beklenen ~%{exp_p * 100:.0f}")

        lines.append("")
        lines.append("BAYRAK BAZINDA KURAKLIK ORANI (bayraklı vs bayraksız)")
        for label, codes in self.RISK_GROUPS:
            flagged = np.array([any(c in r["codes"] for c in codes) for r in rows])
            nf, nn = int(flagged.sum()), int((~flagged).sum())
            if nf == 0 or nn == 0:
                lines.append(f"  {label}: bayraklı {nf} / bayraksız {nn} -> karşılaştırma yok")
                continue
            dr_f, dr_n = drought[flagged].mean() * 100, drought[~flagged].mean() * 100
            mean_f, mean_n = res[flagged].mean(), res[~flagged].mean()
            warn = "  (n<10, güvenme)" if nf < 10 else ""
            lines.append(f"  {label}: bayraklı %{dr_f:.0f} (n={nf}, ort {mean_f:+.1f}) | bayraksız %{dr_n:.0f} (n={nn}, ort {mean_n:+.1f}){warn}")

        lines.append("")
        lines.append("RİSK SEVİYESİ BAZINDA")
        for lvl in ("DÜŞÜK", "ORTA", "YÜKSEK"):
            mask = np.array([r["lvl"] == lvl for r in rows])
            if mask.sum() == 0:
                lines.append(f"  {lvl}: veri yok")
                continue
            lines.append(f"  {lvl}: n={int(mask.sum())} | kuraklık %{drought[mask].mean() * 100:.0f} | ort fark {res[mask].mean():+.1f}")

        mod_rows = [r for r in rows if r["mod"] is not None]
        if len(mod_rows) >= 15:
            x = np.array([r["mod"] - r["m"] for r in mod_rows])
            y = np.array([r["a"] - r["m"] for r in mod_rows])
            sxx = float(np.sum((x - x.mean()) ** 2))
            if sxx > 1e-9:
                slope = float(np.sum((x - x.mean()) * (y - y.mean())) / sxx)
                resid = y - (y.mean() + slope * (x - x.mean()))
                se = math.sqrt(float(np.sum(resid ** 2)) / max(1, len(x) - 2) / sxx)
                lines.append("")
                lines.append(f"MODEL KATKISI: (gerçek-piyasa) ~ k x (model-piyasa) -> k = {slope:.2f} (95% aralık {slope - 1.96 * se:.2f} .. {slope + 1.96 * se:.2f}, n={len(x)})")
                lines.append("  k ~ 0 ise model piyasaya bir şey katmıyor; aralık 0'ı içeriyorsa model katkısı kanıtlanmamış demektir.")
        return "\n".join(lines)

    def _classify_bet_category(self, bet_record):
        raw_type = str(bet_record.get("bet_type", "")).strip().upper()
        if raw_type in ("UNDER", "OVER", "HOME_ML"):
            return raw_type
        bet_str = str(bet_record.get("bet", "")).strip().upper()
        if bet_str.startswith("UNDER"):
            return "UNDER"
        if bet_str.startswith("OVER"):
            return "OVER"
        if "HOME" in bet_str or "ML" in bet_str:
            return "HOME_ML"
        return "OTHER"

    def _analysis_data(self):
        # Sonuçlanmış bahisleri model-piyasa farkına, olasılık farkına ve bot olasılığına göre dilimler
        def decided(b):
            return b.get("status") in ("Won", "Lost")

        def pl_of(b):
            if b.get("is_test"):
                return 0.0
            stake = float(b.get("stake", 0) or 0)
            odds = float(b.get("odds", 0) or 0)
            return stake * (odds - 1.0) if b["status"] == "Won" else -stake

        def brier_of(items):
            vals = []
            for b in items:
                if b.get("true_prob") is None:
                    continue
                p = float(b["true_prob"]) / 100.0
                y = 1.0 if b["status"] == "Won" else 0.0
                vals.append((p - y) ** 2)
            return (sum(vals) / len(vals)) if vals else None

        def summarize(label, items):
            ps = [float(b["true_prob"]) for b in items if b.get("true_prob") is not None]
            errs = [float(b["actual_total"]) - float(b["proj_total"]) for b in items
                    if b.get("actual_total") is not None and (b.get("proj_total") or 0) > 0]
            return {
                "label": label,
                "n": len(items),
                "wins": sum(1 for b in items if b["status"] == "Won"),
                "avg_p": (sum(ps) / len(ps)) if ps else None,
                "brier": brier_of(items),
                "pl": sum(pl_of(b) for b in items),
                "avg_err": (sum(errs) / len(errs)) if errs else None,
            }

        def directional_gap(b):
            g = b.get("raw_gap")
            if g is None:
                return None
            cat = self._classify_bet_category(b)
            if cat == "OVER":
                return float(g)
            if cat == "UNDER":
                return -float(g)
            return None

        done = [b for b in self.placed_bets if decided(b)]
        ou_done = [b for b in done if self._classify_bet_category(b) in ("OVER", "UNDER")]

        gap_defs = [
            ("Model <= piyasa (fark <= 0)", lambda g: g <= 0),
            ("Model piyasadan 0-4 puan iyimser", lambda g: 0 < g <= 4),
            ("Model piyasadan 4-7 puan iyimser", lambda g: 4 < g <= 7),
            ("Model piyasadan 7+ puan iyimser", lambda g: g > 7),
        ]
        gap_rows = []
        for label, cond in gap_defs:
            items = [b for b in ou_done if directional_gap(b) is not None and cond(directional_gap(b))]
            gap_rows.append(summarize(label, items))
        gap_rows.append(summarize("Veri yok (eski kayıt / piyasa girilmemiş)",
                                  [b for b in ou_done if directional_gap(b) is None]))

        cal_defs = [
            ("Bot olasılığı < %60", lambda p: p < 60),
            ("%60 - 70", lambda p: 60 <= p < 70),
            ("%70 - 80", lambda p: 70 <= p < 80),
            ("%80 - 90", lambda p: 80 <= p < 90),
            ("%90+", lambda p: p >= 90),
        ]
        cal_rows = []
        for label, cond in cal_defs:
            items = [b for b in done if b.get("true_prob") is not None and cond(float(b["true_prob"]))]
            cal_rows.append(summarize(label, items))

        pgap_defs = [
            ("Model <= no-vig (fark <= 0)", lambda d: d <= 0),
            ("No-vig'den +0 ile +4 puan üstte", lambda d: 0 < d <= 4),
            ("No-vig'den +4 ile +8 puan üstte", lambda d: 4 < d <= 8),
            ("No-vig'den +8 puan üstte", lambda d: d > 8),
        ]
        pgap_rows = []
        for label, cond in pgap_defs:
            items = [b for b in done if b.get("prob_gap") is not None and cond(float(b["prob_gap"]))]
            pgap_rows.append(summarize(label, items))
        pgap_rows.append(summarize("No-vig verisi yok (karşı oran girilmemiş)",
                                   [b for b in done if b.get("prob_gap") is None]))

        # Gerçek k tahmini: (gerçek - piyasa) ≈ k * (ham model - piyasa)
        xs, ys = [], []
        for b in self.placed_bets:
            if (b.get("raw_gap") is not None and b.get("market_total") and b.get("actual_total") is not None
                    and self._classify_bet_category(b) in ("OVER", "UNDER")):
                xs.append(float(b["raw_gap"]))
                ys.append(float(b["actual_total"]) - float(b["market_total"]))
        k_info = {"n": len(xs), "k": None, "lo": None, "hi": None}
        denom = sum(x * x for x in xs)
        if len(xs) >= 10 and denom > 0:
            k_hat = sum(x * y for x, y in zip(xs, ys)) / denom
            resid = [y - k_hat * x for x, y in zip(xs, ys)]
            s_res = math.sqrt(sum(r * r for r in resid) / (len(xs) - 1))
            se = s_res / math.sqrt(denom)
            k_info.update({"k": k_hat, "lo": k_hat - 1.96 * se, "hi": k_hat + 1.96 * se})
        return {
            "gap_rows": gap_rows,
            "cal_rows": cal_rows,
            "pgap_rows": pgap_rows,
            "overall_brier": brier_of(done),
            "overall_n": len(done),
            "k_info": k_info,
        }


    # ====================================================================
    # ANDROID PORT: arayüzden bağımsız API (Kivy ekranları bunları çağırır)
    # ====================================================================
    def apply_slate_game(self, gi):
        g = self.slate_games[gi]
        self.home_var.set(g["home"])
        self.away_var.set(g["away"])
        self.h_rest_var.set(self._format_rest_label(g["h_rest"]))
        self.a_rest_var.set(self._format_rest_label(g["a_rest"]))
        self.slate_combo.current(gi)

    def scan_slate(self, lines_text, direction):
        """Slate tarama. (baremler, satırlar) döner; hatalı girişte ValueError."""
        tokens = lines_text.replace(";", " ").split()
        idx_map = {round(l, 1): i for i, l in enumerate(LADDER_LINES)}
        try:
            scan_lines = [float(t.replace(",", ".")) for t in tokens]
        except ValueError:
            scan_lines = []
        if (not scan_lines or len(scan_lines) > 6 or
                any(abs((l * 2) % 2 - 1) > 1e-9 or round(l, 1) not in idx_map for l in scan_lines)):
            raise ValueError("1-6 adet barem girin; hepsi .5 ile bitmeli ve 185.5-261.5 arasında olmalı (örn. 205.5 210.5 215.5).")
        is_under = direction == "UNDER"
        sd_ov = self._get_sd_override()
        rows = []
        for gi, g in enumerate(self.slate_games):
            res = self._run_all_modes(
                g["home"], g["away"], "OVER", 220.5, 1.90, g["h_rest"], g["a_rest"],
                market_total=None, opp_odds=None, shrink_k=DEFAULT_SHRINK_K,
                sd_override=sd_ov, use_empirical=False)
            ens = res["ensemble"]
            sims = [res[m]["sim_avg"] for m in ("split_season", "split_l10", "overall")]
            probs = [float(ens["ladder"][idx_map[round(l, 1)]]) for l in scan_lines]
            if is_under:
                probs = [1.0 - p for p in probs]
            rows.append({
                "gi": gi, "g": g, "proj": ens["sim_avg"], "probs": probs,
                "rng": f"{min(sims):.1f}-{max(sims):.1f}",
                "risk": self.compute_risk_flags(g["home"], g["away"], g["h_rest"], g["a_rest"]),
            })
        if is_under:
            rows.sort(key=lambda x: (not x["risk"].get("slow_pair"), x["proj"]))
        else:
            rows.sort(key=lambda x: x["proj"], reverse=True)
        out = []
        for r in rows:
            rk, g = r["risk"], r["g"]
            pi = rk.get("pace_info")
            if is_under:
                tag = "hot" if rk.get("slow_pair") else ""
                sig = "ALT ADAYI" if rk.get("slow_pair") else "-"
            else:
                sig = f"{rk['level']} ({rk['score']})"
                if rk["level"] == "YÜKSEK":
                    tag = "risky"
                elif r["probs"] and r["probs"][0] >= 0.90:
                    tag = "hot"
                else:
                    tag = ""
            out.append({
                "gi": r["gi"], "tag": tag,
                "match": f"{g['away']} @ {g['home']}",
                "rest": f"{self._format_rest_label(g['h_rest'])} v {self._format_rest_label(g['a_rest'])}",
                "proj": f"{r['proj']:.1f}", "rng": r["rng"],
                "tempo": f"{pi[0]:.1f} / {pi[1]:.1f}" if pi else "-",
                "sig": sig,
                "probs": [f"%{p * 100:.1f}" for p in r["probs"]],
                "flags": ", ".join(self._risk_short(c) for c in rk["codes"]) or "-",
            })
        return scan_lines, out

    # ---- bahis kaydı / tracker ----
    def default_stake(self):
        return round(self.bankroll * 0.02, 2)

    def place_bet(self, stake, is_test, note):
        s = self.last_sim_data
        if not s:
            raise ValueError("Önce simülasyon çalıştırın.")
        if not math.isfinite(stake) or stake < 0:
            raise ValueError("Geçerli bir bahis tutarı girin (0 veya üzeri).")
        b_type = s["bet_type"]
        bet_label = "HOME ML" if b_type == "HOME_ML" else f"{b_type} {s['line']}"
        rec = {
            "match": s["match"], "bet_type": b_type, "bet": bet_label, "odds": s["odds"],
            "stake": stake, "is_test": bool(is_test),
            "active_mode": s.get("active_mode", "split_season"),
            "proj_total": s.get("proj_total", 0.0), "proj_margin": s.get("proj_margin", 0.0),
            "actual_total": None, "market_total": s.get("market_total"),
            "sd_used": s.get("sd_used"), "raw_total_model": s.get("raw_total_model"),
            "shrink_k": s.get("shrink_k"), "raw_gap": s.get("raw_gap"), "prob_gap": s.get("prob_gap"),
            "true_prob": s["true_prob"], "win_prob": s.get("win_prob", s["true_prob"]),
            "push_prob": s.get("push_prob", 0.0), "implied_prob": s["implied_prob"],
            "edge": s["edge"], "ev": s["ev"], "all_modes_probs": s.get("all_modes_probs", {}),
            "risk_score": s.get("risk_score"), "risk_level": s.get("risk_level"),
            "risk_codes": s.get("risk_codes"), "note": (note or "").strip(), "status": "Pending",
        }
        self.placed_bets.append(rec)
        self.save_data()
        return rec

    def set_bankroll(self, value):
        v = float(str(value).strip().replace(",", "."))
        if not math.isfinite(v):
            raise ValueError
        self.bankroll = v
        self.save_data()

    def mark_bet(self, idx, status):
        self.placed_bets[idx]["status"] = status
        self.save_data()

    def set_bet_actual_total(self, idx, value):
        pts = float(str(value).strip().replace(",", "."))
        if pts < 0 or not math.isfinite(pts):
            raise ValueError
        self.placed_bets[idx]["actual_total"] = int(round(pts)) if pts.is_integer() else pts
        self.save_data()

    def set_bet_note(self, idx, note):
        self.placed_bets[idx]["note"] = (note or "").strip()
        self.save_data()

    def delete_bet(self, idx):
        del self.placed_bets[idx]
        self.save_data()

    def tracker_stats(self):
        total_staked = total_returned = 0.0
        won = lost = t_won = t_lost = t_pend = 0
        abs_err, sgn_err = [], []
        cat = {k: {"won": 0, "lost": 0, "pending": 0, "staked": 0.0, "ret": 0.0}
               for k in ("UNDER", "OVER", "HOME_ML")}
        for b in self.placed_bets:
            c = self._classify_bet_category(b)
            if b.get("is_test"):
                if b["status"] == "Won":
                    t_won += 1
                elif b["status"] == "Lost":
                    t_lost += 1
                else:
                    t_pend += 1
            else:
                total_staked += b["stake"]
                if b["status"] == "Won":
                    total_returned += b["stake"] * b["odds"]
                    won += 1
                    if c in cat:
                        cat[c]["won"] += 1
                        cat[c]["staked"] += b["stake"]
                        cat[c]["ret"] += b["stake"] * b["odds"]
                elif b["status"] == "Lost":
                    lost += 1
                    if c in cat:
                        cat[c]["lost"] += 1
                        cat[c]["staked"] += b["stake"]
                elif c in cat:
                    cat[c]["pending"] += 1
            pt, at = b.get("proj_total", 0.0), b.get("actual_total")
            if at is not None and pt and pt > 0:
                e = float(at) - float(pt)
                abs_err.append(abs(e))
                sgn_err.append(e)
        curr = self.bankroll - total_staked + total_returned
        profit = curr - self.bankroll
        roi = (profit / self.bankroll * 100) if self.bankroll > 0 else 0.0
        dec = won + lost
        wr = (won / dec * 100) if dec else 0.0

        def cat_txt(s):
            d = s["won"] + s["lost"]
            if d == 0:
                return "0.0% (0/0)" + (f" | {s['pending']} Pending" if s["pending"] else "")
            pl = s["ret"] - s["staked"]
            return f"%{s['won'] / d * 100:.1f} ({s['won']}/{d}) | P/L: {pl:+.2f} TL"

        td = t_won + t_lost
        test_txt = ("0.0% (0/0)" if td == 0 else f"%{t_won / td * 100:.1f} ({t_won}/{td})") + (f" | {t_pend}P" if t_pend else "")
        return {
            "Başlangıç": f"{self.bankroll:.2f} TL", "Güncel kasa": f"{curr:.2f} TL",
            "Toplam yatırılan": f"{total_staked:.2f} TL", "Net kâr": f"{profit:+.2f} TL",
            "ROI": f"{roi:+.2f}%", "Kazanma oranı": f"{wr:.1f}% ({won}/{dec})",
            "Ort. toplam hatası": (f"{float(np.mean(abs_err)):.1f} ({float(np.mean(sgn_err)):+.1f})" if abs_err else "-"),
            "UNDER": cat_txt(cat["UNDER"]), "OVER": cat_txt(cat["OVER"]),
            "HOME ML": cat_txt(cat["HOME_ML"]), "Test bahisleri": test_txt,
        }

    def bet_summary_line(self, idx):
        b = self.placed_bets[idx]
        pre = "[TEST] " if b.get("is_test") else ""
        note = "* " if (b.get("note") or "").strip() else ""
        pt, at = b.get("proj_total", 0.0), b.get("actual_total")
        act = f" | Gerçek {at} ({float(at) - float(pt):+.1f})" if (at is not None and pt) else ""
        return (f"{pre}{note}{b['match']}\n{b['bet']} @ {b['odds']} | Stake {b['stake']:.2f} | "
                f"Edge {b.get('edge', 0):+.1f}% EV {b.get('ev', 0):+.1f}%{act} | {b['status']}")

    # ---- maç logu / arşiv / analiz ----
    @staticmethod
    def _date_key_of(e):
        raw = e.get("date", "")
        if isinstance(raw, datetime.datetime):
            return raw
        if isinstance(raw, datetime.date):
            return datetime.datetime.combine(raw, datetime.time.min)
        raw = str(raw or "").strip()
        for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%d.%m.%Y"):
            try:
                return datetime.datetime.strptime(raw[:19], fmt)
            except (ValueError, TypeError):
                continue
        return datetime.datetime.min

    def game_log_rows(self, played):
        """played=True: oynanmış, False: oynanacak. [(index, metin, durum)]"""
        out = []
        order = sorted(range(len(self.game_log)), key=lambda i: self._date_key_of(self.game_log[i]), reverse=True)
        for i in order:
            try:
                e = self.game_log[i]
                is_played = (e.get("actual_total") is not None) or (self._date_key_of(e).date() < datetime.date.today())
                if is_played != played:
                    continue
                m, a, mod = e.get("market_total"), e.get("actual_total"), e.get("model_total")
                r = self._result_of(e, DROUGHT_DROP)
                flags = ", ".join(self._risk_short(c) for c in (e.get("risk_codes") or [])) or "-"
                f = lambda v: f"{v:.1f}" if v is not None else "-"
                diff = f"{r['diff']:+.1f}" if r["diff"] is not None else "-"
                txt = (f"{e.get('date', '')}  {e.get('away')} @ {e.get('home')}\n"
                       f"Model {f(mod)} | Piyasa {f(m)} | Gerçek {f(a)} | Fark {diff} {r['side'] or ''} | {r['status']}\n"
                       f"Risk {e.get('risk_level', '-')} ({e.get('risk_score', 0)}) | {flags}")
                out.append((i, txt, r["status"]))
            except Exception:
                continue
        return out

    def game_log_summary(self):
        s = self.summarize_results(self.game_log, DROUGHT_DROP)
        a = s["all"]
        pc = f"%{a['pct']:.0f}" if a["pct"] is not None else "-"
        return (f"Kayıtlı {len(self.game_log)} | biten {a['n']}: KAZANDI {a['win']} ({pc}) / "
                f"KAYBETTİ {a['loss']} | ALT {a['alt']} / ÜST {a['ust']}")

    def set_game_value(self, idx, field, value):
        v = float(str(value).strip().replace(",", "."))
        if not (100.0 <= v <= 400.0):
            raise ValueError("100-400 arası bir değer girin.")
        self.game_log[idx][field] = v
        self.save_game_log()

    def fetch_results_async(self, on_done):
        """Eksik final skorlarını arka planda çeker; on_done(mesaj) ana iş parçacığında çağrılır."""
        if not NBA_API_AVAILABLE:
            on_done("nba_api yüklü değil.")
            return
        pend = sorted({e["date"] for e in self.game_log if e.get("actual_total") is None and e.get("date")})
        if not pend:
            on_done("Sonucu eksik maç yok.")
            return

        def worker():
            results, errs = {}, []
            for d in pend:
                try:
                    for (h, a), tot in self._fetch_final_totals(d).items():
                        results[(d, h, a)] = tot
                except Exception as exc:
                    errs.append(f"{d}: {exc}")
                time.sleep(3.0)
            self.root.after(0, lambda: done(results, errs))

        def done(results, errs):
            filled = 0
            for e in self.game_log:
                key = (e.get("date"), e.get("home"), e.get("away"))
                if e.get("actual_total") is None and key in results:
                    e["actual_total"] = float(results[key])
                    qs = self._quarter_sink.get(key)
                    if qs:
                        e["actual_q"] = qs
                    filled += 1
            if filled:
                self.save_game_log()
            msg = f"{filled} maçın final skoru dolduruldu."
            if errs:
                msg += "\n\nHatalar:\n" + "\n".join(errs[:3])
            on_done(msg)

        threading.Thread(target=worker, daemon=True).start()

    def game_log_analysis_text(self):
        return self.analyze_game_log_text() + "\n\n" + self.analyze_quarter_text()

    def archive_view(self, res="Hepsi", risk="Hepsi", needle="", thr=DROUGHT_DROP):
        self._archive_sync()
        needle = (needle or "").strip().lower()
        rows = []
        for k, e in self.archive.items():
            r = self._result_of(e, thr)
            if res != "Hepsi" and r["status"] != res:
                continue
            if risk != "Hepsi" and e.get("risk_level") != risk:
                continue
            if needle and needle not in f"{e.get('date', '')} {e.get('home', '')} {e.get('away', '')}".lower():
                continue
            rows.append(e)
        rows.sort(key=self._date_key_of, reverse=True)
        summary = (f"Arşivde toplam {len(self.archive)} maç | filtreye uyan: {len(rows)}\n\n"
                   + self._summary_text(self.summarize_results(rows, thr), thr))
        lines = []
        for e in rows[:400]:
            r = self._result_of(e, thr)
            f = lambda v: f"{v:.1f}" if v is not None else "-"
            lines.append((r["status"],
                          f"{e.get('date', '')}  {e.get('away')} @ {e.get('home')}\n"
                          f"Model {f(e.get('model_total'))} | Piyasa {f(e.get('market_total'))} | "
                          f"Gerçek {f(e.get('actual_total'))} | {r['status']} | Risk {e.get('risk_level', '-')}"))
        return summary, lines, rows

    def archive_export(self, rows, thr=DROUGHT_DROP):
        return self._export_archive_csv(rows, thr)

    def analysis_text(self):
        data = self._analysis_data()

        def fmt(r):
            if r["n"] == 0:
                return f"  {r['label']}: n=0"
            wr = r["wins"] / r["n"] * 100.0
            avg_p = f"%{r['avg_p']:.1f}" if r["avg_p"] is not None else "-"
            diff = f"{wr - r['avg_p']:+.1f}" if r["avg_p"] is not None else "-"
            br = f"{r['brier']:.3f}" if r["brier"] is not None else "-"
            err = f"{r['avg_err']:+.1f}" if r["avg_err"] is not None else "-"
            star = " *" if r["n"] < 10 else ""
            return (f"  {r['label']}\n     n={r['n']}{star} | kazanma %{wr:.1f} ({r['wins']}/{r['n']}) | "
                    f"bot {avg_p} | fark {diff} | Brier {br} | P/L {r['pl']:+.2f} | ort. hata {err}")

        parts = []
        for title, key in (("1) Ham model - piyasa farkına göre", "gap_rows"),
                           ("2) Kalibrasyon: bot olasılığı ne kadar tutuyor?", "cal_rows"),
                           ("3) Model - No-Vig piyasa farkına göre", "pgap_rows")):
            parts.append(title)
            parts.extend(fmt(r) for r in data[key])
            parts.append("")
        brier_all = (f"{data['overall_brier']:.4f} (n={data['overall_n']})"
                     if data["overall_brier"] is not None else "yetersiz veri")
        ki = data["k_info"]
        if ki["k"] is None:
            parts.append(f"Genel Brier: {brier_all}\nTahmini gerçek k: yetersiz veri ({ki['n']}/10 sonuçlu OVER/UNDER bahsi)")
        else:
            wide = (ki["hi"] - ki["lo"]) > 0.5
            verdict = ("Aralık çok geniş: k'yı DEĞİŞTİRME." if wide
                       else "Aralık dar: k'yı bu değere doğru ayarlamayı düşünebilirsin.")
            parts.append(f"Genel Brier: {brier_all}\nTahmini gerçek k: {ki['k']:.2f} "
                         f"(95% CI {ki['lo']:.2f}..{ki['hi']:.2f}, n={ki['n']})\n{verdict}")
        parts.append("\n* n < 10: örnek çok küçük. Brier: 0.000 mükemmel, 0.250 rastgele.")
        return "\n".join(parts)

