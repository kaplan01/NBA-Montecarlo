"""NBA Monte Carlo Pro - Android (Kivy) arayüzü.

Model/veri mantığı core.py içindedir (orijinal masaüstü uygulamasından aynen alındı).
Bu dosya yalnızca ekranları çizer ve core'daki vekil (proxy) nesnelere bağlar.
"""
import os
import sys
import traceback

from kivy.animation import Animation
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.screenmanager import Screen, ScreenManager, NoTransition
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner, SpinnerOption
from kivy.uix.textinput import TextInput
from kivy.uix.togglebutton import ToggleButton
from kivy import kivy_data_dir

BG = (0.059, 0.090, 0.165, 1)
PANEL = (0.118, 0.161, 0.231, 1)
AMBER = (0.96, 0.62, 0.04, 1)
SKY = (0.22, 0.74, 0.97, 1)
GREEN = (0.06, 0.73, 0.51, 1)
RED = (0.96, 0.25, 0.37, 1)
VIOLET = (0.65, 0.55, 0.98, 1)
GREY = (0.39, 0.45, 0.55, 1)
TXT = (0.9, 0.93, 0.97, 1)
DIM = (0.58, 0.64, 0.72, 1)

MONO = os.path.join(kivy_data_dir, "fonts", "RobotoMono-Regular.ttf")
if not os.path.exists(MONO):
    MONO = "Roboto"

Window.clearcolor = BG
_core = None          # core modülü (veri klasörü ayarlandıktan sonra import edilir)
app_logic = None      # core.NBABetApp örneği


def clean(text):
    """Roboto'da olmayan emoji/ok simgelerini (kutu olarak görünenler) at."""
    out = "".join(ch for ch in str(text) if ord(ch) < 0x2000 or 0x2010 <= ord(ch) <= 0x206F)
    return out.strip()


class WrapOption(SpinnerOption):
    """Uzun metinleri alt satıra saran açılır liste öğesi."""
    def __init__(self, **kw):
        super().__init__(**kw)
        self.font_size = sp(11)
        self.size_hint_y = None
        self.height = dp(58)
        self.halign = "center"
        self.valign = "middle"
        self.bind(width=lambda w, v: setattr(w, "text_size", (v - dp(12), None)))


def hexcolor(h, default=DIM):
    try:
        h = h.lstrip("#")
        return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)) + (1,)
    except Exception:
        return default


def mk_button(text, color=PANEL, fg=TXT, **kw):
    b = Button(text=text, background_normal="", background_color=color, color=fg,
               font_size=sp(13), bold=True, size_hint_y=None, height=dp(44), **kw)
    return b


def mk_label(text, color=TXT, size=13, bold=False, **kw):
    lb = Label(text=text, color=color, font_size=sp(size), bold=bold, halign="left",
               valign="middle", size_hint_y=None, **kw)
    lb.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
    lb.bind(texture_size=lambda w, ts: setattr(w, "height", max(dp(24), ts[1] + dp(6))))
    return lb


def mk_input(text="", hint="", **kw):
    return TextInput(text=text, hint_text=hint, multiline=False, font_size=sp(14),
                     background_color=PANEL, foreground_color=TXT, cursor_color=TXT,
                     hint_text_color=GREY, size_hint_y=None, height=dp(42),
                     padding=(dp(8), dp(10)), write_tab=False, **kw)


def mk_spinner(text, values, **kw):
    sp_ = Spinner(text=text, values=values, background_normal="", background_color=PANEL,
                  color=TXT, font_size=sp(13), size_hint_y=None, height=dp(42), **kw)
    return sp_


def mono_label(text="", color=SKY, size=10):
    lb = Label(text=text, color=color, font_size=sp(size), font_name=MONO, halign="left",
               valign="top", size_hint_y=None, markup=False)
    lb.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
    lb.bind(texture_size=lambda w, ts: setattr(w, "height", ts[1] + dp(12)))
    return lb


def scroll_of(content):
    sv = ScrollView(do_scroll_x=False, bar_width=dp(4))
    sv.add_widget(content)
    return sv


def vbox(**kw):
    b = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(6), padding=dp(10), **kw)
    b.bind(minimum_height=b.setter("height"))
    return b


def popup(title, message, kind="info"):
    color = {"error": RED, "warning": AMBER}.get(kind, SKY)
    view = ModalView(size_hint=(0.92, None), height=dp(320), background_color=(0, 0, 0, 0.6))
    box = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
    with box.canvas.before:
        from kivy.graphics import Color, Rectangle
        Color(*PANEL)
        rect = Rectangle(pos=box.pos, size=box.size)
    box.bind(pos=lambda w, v: setattr(rect, "pos", v), size=lambda w, v: setattr(rect, "size", v))
    box.add_widget(Label(text=title, color=color, bold=True, font_size=sp(15), size_hint_y=None, height=dp(28)))
    inner = vbox()
    inner.add_widget(mk_label(message, size=12))
    box.add_widget(scroll_of(inner))
    ok = mk_button("TAMAM", color)
    ok.bind(on_release=lambda *_: view.dismiss())
    box.add_widget(ok)
    view.add_widget(box)
    view.open()


def ask_text(title, message, initial, on_ok, multiline=False):
    view = ModalView(size_hint=(0.92, None), height=dp(300 if multiline else 230), background_color=(0, 0, 0, 0.6))
    box = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
    from kivy.graphics import Color, Rectangle
    with box.canvas.before:
        Color(*PANEL)
        rect = Rectangle(pos=box.pos, size=box.size)
    box.bind(pos=lambda w, v: setattr(rect, "pos", v), size=lambda w, v: setattr(rect, "size", v))
    box.add_widget(Label(text=title, color=AMBER, bold=True, font_size=sp(15), size_hint_y=None, height=dp(28)))
    if message:
        box.add_widget(mk_label(message, size=12))
    ti = mk_input(initial)
    if multiline:
        ti.multiline = True
        ti.size_hint_y = 1
    box.add_widget(ti)
    row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
    cancel = mk_button("İPTAL", GREY)
    ok = mk_button("KAYDET", GREEN, (0.06, 0.09, 0.16, 1))
    cancel.bind(on_release=lambda *_: view.dismiss())

    def _ok(*_):
        view.dismiss()
        on_ok(ti.text)
    ok.bind(on_release=_ok)
    row.add_widget(cancel)
    row.add_widget(ok)
    box.add_widget(row)
    view.add_widget(box)
    view.open()


def safe(fn):
    """Buton olaylarında hata olursa uygulama kapanmasın, popup göstersin."""
    def wrap(*a, **k):
        try:
            return fn(*a, **k)
        except Exception as exc:
            traceback.print_exc()
            popup("Hata", f"{type(exc).__name__}: {exc}", "error")
    return wrap


class HeaderScreen(Screen):
    """Üst bar (geri butonu + başlık) olan ekranların tabanı."""
    title = "Ekran"

    def __init__(self, nav, **kw):
        super().__init__(**kw)
        self.nav = nav
        self.root_box = BoxLayout(orientation="vertical")
        bar = BoxLayout(size_hint_y=None, height=dp(48), padding=dp(4), spacing=dp(6))
        back = mk_button("< Geri", PANEL, AMBER)
        back.size_hint_x = None
        back.width = dp(90)
        back.bind(on_release=lambda *_: nav("main"))
        bar.add_widget(back)
        bar.add_widget(Label(text=self.title, color=AMBER, bold=True, font_size=sp(15)))
        self.root_box.add_widget(bar)
        self.body = BoxLayout(orientation="vertical")
        self.root_box.add_widget(self.body)
        self.add_widget(self.root_box)

    def on_pre_enter(self, *a):
        try:
            self.refresh()
        except Exception as exc:
            traceback.print_exc()
            popup("Hata", f"{type(exc).__name__}: {exc}", "error")

    def refresh(self):
        pass



# ------------------------------------------------------------------ AÇILIŞ ANİMASYONU
APP_DIR = os.path.dirname(os.path.abspath(__file__))   # chdir'den ÖNCE hesaplanır


def _asset(name):
    """Görsel/ses dosyasını uygulama klasöründe bulur (Android'de ANDROID_ARGUMENT)."""
    for base in (os.environ.get("ANDROID_ARGUMENT"), APP_DIR, os.getcwd()):
        if base:
            p = os.path.join(base, name)
            if os.path.exists(p):
                return p
    return ""


class IntroScreen(Screen):
    """Top düşer + zıplar, halkalar nabız gibi parlar, GOOOAL! yazısı + gol sesi."""

    def __init__(self, nav, **kw):
        super().__init__(**kw)
        self.nav = nav
        self._finished = False
        self._sound = None
        self._anims = []
        root = FloatLayout()
        self.rings = Image(source=_asset("rings.png"), size_hint=(None, None), size=(dp(340), dp(340)),
                           pos_hint={"center_x": 0.5, "center_y": 0.58}, opacity=0)
        self.ball = Image(source=_asset("ball.png"), size_hint=(None, None), size=(dp(180), dp(180)),
                          pos_hint={"center_x": 0.5}, y=Window.height + dp(200))
        for im in (self.rings, self.ball):
            if im.texture is None:          # yüklenemediyse beyaz kutu çizme
                im.color = (1, 1, 1, 0)
        self.goal = Label(text="GOOOAL!", color=(1.0, 0.93, 0.24, 1), bold=True, font_size=sp(8),
                          opacity=0, size_hint=(1, None), height=dp(90),
                          pos_hint={"center_x": 0.5, "center_y": 0.30})
        self.sub = Label(text="NBA MONTE CARLO PRO", color=AMBER, bold=True, font_size=sp(14), opacity=0,
                         size_hint=(1, None), height=dp(30), pos_hint={"center_x": 0.5, "center_y": 0.22})
        self.dbg = Label(text="", color=(0.58, 0.64, 0.72, 1), font_size=sp(10), size_hint=(1, None),
                         height=dp(40), pos_hint={"center_x": 0.5, "center_y": 0.10},
                         halign="center", valign="middle")
        self.dbg.bind(width=lambda w, v: setattr(w, "text_size", (v - dp(20), None)))
        for w in (self.rings, self.ball, self.goal, self.sub, self.dbg):
            root.add_widget(w)
        self.add_widget(root)

    def on_enter(self, *a):
        self._finished = False
        target_y = Window.height * 0.58 - dp(90)
        drop = Animation(y=target_y, d=1.0, t="out_bounce")
        drop.start(self.ball)
        pulse = (Animation(opacity=1.0, d=0.7, t="in_out_sine") + Animation(opacity=0.4, d=0.7, t="in_out_sine"))
        pulse.repeat = True
        pulse.start(self.rings)
        grow = Animation(width=dp(380), height=dp(380), d=1.4, t="out_sine")
        grow.start(self.rings)
        Clock.schedule_once(self._play_sound, 0.30)
        Clock.schedule_once(self._show_goal, 1.0)
        Clock.schedule_once(self.finish, 3.6)
        self._anims = [drop, pulse, grow]

    def _play_sound(self, dt):
        path = _asset("goal.wav")
        if not path:
            self._dbg("Ses dosyasi APK'da yok. buildozer.spec -> source.include_exts sonuna ,wav ekle")
            return
        errs = []
        try:                                     # 1) Kivy / SDL2
            from kivy.core.audio import SoundLoader
            self._sound = SoundLoader.load(path)
            if self._sound:
                self._sound.volume = 1.0
                self._sound.play()
                return
            errs.append("SoundLoader None")
        except Exception as exc:
            errs.append(f"kivy:{type(exc).__name__}")
        try:                                     # 2) Android MediaPlayer
            from jnius import autoclass
            MediaPlayer = autoclass("android.media.MediaPlayer")
            self._mp = MediaPlayer()
            self._mp.setDataSource(path)
            self._mp.prepare()
            self._mp.start()
            return
        except Exception as exc:
            errs.append(f"android:{type(exc).__name__}")
        self._dbg("Ses calinamadi: " + ", ".join(errs))

    def _dbg(self, text):
        print("[intro]", text)
        self.dbg.text = text

    def _show_goal(self, dt):
        Animation(font_size=sp(56), opacity=1, d=0.4, t="out_back").start(self.goal)
        Animation(opacity=1, d=0.6).start(self.sub)

    def on_touch_down(self, touch):
        self.finish()
        return True

    def finish(self, *a):
        if self._finished:
            return
        self._finished = True
        for ev in (self._play_sound, self._show_goal, self.finish):
            Clock.unschedule(ev)
        try:
            Animation.cancel_all(self.rings)
            Animation.cancel_all(self.ball)
        except Exception:
            pass
        self.nav("main")

# ------------------------------------------------------------------ ANA EKRAN
class MainScreen(Screen):
    def __init__(self, nav, **kw):
        super().__init__(**kw)
        self.nav = nav
        a = app_logic
        content = vbox()

        content.add_widget(mk_label("NBA MONTE CARLO PRO v7.5", AMBER, 17, True))
        self.status = mk_label("", DIM, 11)
        content.add_widget(self.status)
        a.status_lbl.listen(lambda p: (setattr(self.status, "text", clean(p.get("text", ""))),
                                       setattr(self.status, "color", hexcolor(p.get("fg", "#94a3b8")))))

        # üst butonlar
        r1 = GridLayout(cols=2, size_hint_y=None, height=dp(44), spacing=dp(6))
        self.slate_btn = mk_button("", PANEL, AMBER)
        self.slate_btn.bind(on_release=safe(lambda *_: a.start_slate_thread()))
        self.fetch_btn = mk_button("", PANEL, SKY)
        self.fetch_btn.bind(on_release=safe(lambda *_: a.start_fetch_thread()))
        for b, px in ((self.slate_btn, a.slate_btn), (self.fetch_btn, a.fetch_btn)):
            px.listen(lambda p, b=b: (setattr(b, "text", clean(p.get("text", ""))),
                                      setattr(b, "disabled", p.get("state") == "disabled")))
            r1.add_widget(b)
        content.add_widget(r1)

        r2 = GridLayout(cols=4, size_hint_y=None, height=dp(44), spacing=dp(6))
        for txt, col, scr in (("TRACKER", GREEN, "tracker"), ("MAÇ LOGU", AMBER, "gamelog"),
                              ("ARŞİV", (0.98, 0.75, 0.14, 1), "archive"), ("ANALİZ", VIOLET, "analysis")):
            b = mk_button(txt, PANEL, col)
            b.font_size = sp(11)
            b.bind(on_release=lambda _b, s=scr: nav(s))
            r2.add_widget(b)
        content.add_widget(r2)

        # slate seçici
        content.add_widget(mk_label("Daily Slate:", AMBER, 12, True))
        self.slate_spin = mk_spinner("", [], option_cls=WrapOption)
        self.slate_spin.height = dp(66)
        self.slate_spin.font_size = sp(11)
        self.slate_spin.halign = "center"
        self.slate_spin.valign = "middle"
        self.slate_spin.bind(width=lambda w, v: setattr(w, "text_size", (v - dp(16), None)))
        content.add_widget(self.slate_spin)
        a.slate_combo.listen(self._on_combo_props)
        a.slate_var.listen(lambda v: setattr(self.slate_spin, "text", v) if self.slate_spin.text != v else None)
        self.slate_spin.bind(text=self._on_slate_pick)

        # analiz modu
        content.add_widget(mk_label("Primary Analysis Mode:", TXT, 12, True))
        self.mode_spin = mk_spinner("", ["ensemble", "split_season", "split_l10", "overall"])
        self._bind_spinner(self.mode_spin, a.mode_var)
        content.add_widget(self.mode_spin)

        # takımlar
        for label, var, rest in (("Home Team:", a.home_var, a.h_rest_var), ("Away Team:", a.away_var, a.a_rest_var)):
            row = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(6))
            sp_team = mk_spinner("", a.teams_list)
            self._bind_spinner(sp_team, var)
            sp_rest = mk_spinner("", ["0 (B2B)", "1", "2+"])
            sp_rest.size_hint_x = 0.35
            self._bind_spinner(sp_rest, rest)
            row.add_widget(sp_team)
            row.add_widget(sp_rest)
            content.add_widget(mk_label(label + "   (sağda: dinlenme)", DIM, 11))
            content.add_widget(row)

        # bahis tipi
        content.add_widget(mk_label("Bet Type:", TXT, 12, True))
        bt = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(6))
        self.bt_buttons = {}
        for txt, val, col in (("OVER", "OVER", SKY), ("UNDER", "UNDER", RED), ("HOME ML", "HOME_ML", GREEN)):
            tb = ToggleButton(text=txt, group="bettype", allow_no_selection=False, background_normal="",
                              background_down="", background_color=PANEL, color=col, font_size=sp(13), bold=True)
            tb.bind(on_release=lambda _b, v=val: (a.bet_type_var.set(v), a.on_bet_type_change()))
            self.bt_buttons[val] = tb
            bt.add_widget(tb)
        content.add_widget(bt)
        a.bet_type_var.listen(self._on_bet_type)

        # line / odds
        row = GridLayout(cols=2, size_hint_y=None, height=dp(68), spacing=dp(6))
        c1 = BoxLayout(orientation="vertical")
        self.line_lbl = mk_label("Line:", TXT, 12, True)
        c1.add_widget(self.line_lbl)
        self.line_in = self._bind_entry(a.line_entry)
        c1.add_widget(self.line_in)
        a.line_lbl.listen(lambda p: (setattr(self.line_lbl, "text", p.get("text", "")),
                                     setattr(self.line_lbl, "color", hexcolor(p.get("fg", "#cbd5e1")))))
        c2 = BoxLayout(orientation="vertical")
        c2.add_widget(mk_label("Odds:", TXT, 12, True))
        c2.add_widget(self._bind_entry(a.odds_entry))
        row.add_widget(c1)
        row.add_widget(c2)
        content.add_widget(row)

        # gelişmiş
        content.add_widget(mk_label("Gelişmiş (opsiyonel)", DIM, 11, True))
        adv = GridLayout(cols=2, size_hint_y=None, spacing=dp(6), row_default_height=dp(66), row_force_default=True)
        adv.bind(minimum_height=adv.setter("height"))
        for label, ent in (("Piyasa Ana Toplamı", a.market_total_entry), ("Karşı Taraf Oranı", a.opp_odds_entry),
                           ("Shrink k (0-1)", a.shrink_entry), ("Toplam SD (0=oto)", a.sd_entry),
                           ("Çeyrek eşiği", a.q_thr_entry), ("Kaçın eşiği % (çeyrek)", a.q_skip_entry)):
            cell = BoxLayout(orientation="vertical")
            cell.add_widget(mk_label(label, DIM, 11))
            cell.add_widget(self._bind_entry(ent))
            adv.add_widget(cell)
        content.add_widget(adv)

        self.emp = ToggleButton(text="Deneysel kuyruk: KAPALI", background_normal="", background_down="",
                                background_color=PANEL, color=DIM, size_hint_y=None, height=dp(40), font_size=sp(12))
        self.emp.bind(state=lambda w, s: (a.empirical_var.set(s == "down"),
                                          setattr(w, "text", "Deneysel kuyruk: AÇIK" if s == "down" else "Deneysel kuyruk: KAPALI")))
        content.add_widget(self.emp)

        # aksiyonlar
        sim = mk_button("SIMULATE MATCH", AMBER, (0.06, 0.09, 0.16, 1))
        sim.bind(on_release=safe(lambda *_: a.calculate()))
        content.add_widget(sim)
        self.place_btn = mk_button("PLACE BET (SAVE)", GREEN, (0.06, 0.09, 0.16, 1))
        self.place_btn.bind(on_release=safe(lambda *_: self.open_place_bet()))
        a.place_bet_btn.listen(lambda p: setattr(self.place_btn, "disabled", p.get("state") == "disabled"))
        content.add_widget(self.place_btn)
        scan = mk_button("TÜM SLATE'İ TARA", VIOLET, (0.06, 0.09, 0.16, 1))
        scan.bind(on_release=lambda *_: nav("scan"))
        content.add_widget(scan)
        self.q_btn = mk_button("", (0.96, 0.45, 0.71, 1), (0.06, 0.09, 0.16, 1))
        self.q_btn.bind(on_release=safe(lambda *_: a.start_quarter_history_thread()))
        a.quarter_btn.listen(lambda p: (setattr(self.q_btn, "text", clean(p.get("text", ""))),
                                        setattr(self.q_btn, "disabled", p.get("state") == "disabled")))
        content.add_widget(self.q_btn)

        self.result = mono_label("")
        a.result_text.listen_text(lambda t: setattr(self.result, "text", t))
        content.add_widget(self.result)

        self.add_widget(scroll_of(content))

    # ---- bağlama yardımcıları ----
    def _bind_spinner(self, spinner, var):
        spinner.text = str(var.get())
        var.listen(lambda v: setattr(spinner, "text", v) if spinner.text != v else None)
        spinner.bind(text=lambda w, t: var.set(t))

    def _bind_entry(self, ent):
        ti = mk_input(ent.get(), input_filter=None)
        ent.var.listen(lambda v: setattr(ti, "text", v) if ti.text != v else None)
        ti.bind(text=lambda w, t: ent.var.set(t))
        ent.listen(lambda p: setattr(ti, "disabled", p.get("state") == "disabled"))
        return ti

    def _on_combo_props(self, props):
        vals = [str(v) for v in (props.get("values") or [])]
        self.slate_spin.values = vals

    def _on_slate_pick(self, spinner, text):
        a = app_logic
        vals = list(a.slate_combo.props.get("values") or [])
        if text in vals:
            a.slate_var.set(text)
            a.on_slate_selected()

    def _on_bet_type(self, value):
        for k, tb in self.bt_buttons.items():
            tb.state = "down" if k == value else "normal"
            tb.background_color = (0.2, 0.28, 0.4, 1) if k == value else PANEL

    # ---- bahis kaydı ----
    def open_place_bet(self):
        a = app_logic
        if not a.last_sim_data:
            popup("Bilgi", "Önce SIMULATE MATCH çalıştırın.")
            return
        view = ModalView(size_hint=(0.94, None), height=dp(400), background_color=(0, 0, 0, 0.6))
        box = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        from kivy.graphics import Color, Rectangle
        with box.canvas.before:
            Color(*PANEL)
            rect = Rectangle(pos=box.pos, size=box.size)
        box.bind(pos=lambda w, v: setattr(rect, "pos", v), size=lambda w, v: setattr(rect, "size", v))
        box.add_widget(Label(text="Place Bet & Match Note", color=AMBER, bold=True, font_size=sp(15),
                             size_hint_y=None, height=dp(28)))
        box.add_widget(mk_label(f"Bankroll: {a.bankroll:.2f} TL\nBahis tutarı (0 TL olabilir):", TXT, 12))
        stake = mk_input(str(a.default_stake()))
        box.add_widget(stake)
        test = ToggleButton(text="Deneme / Test Bahsi: KAPALI", background_normal="", background_down="",
                            background_color=(0.2, 0.28, 0.4, 1), color=AMBER, size_hint_y=None,
                            height=dp(40), font_size=sp(12))

        def on_test(w, s):
            w.text = "Deneme / Test Bahsi: AÇIK" if s == "down" else "Deneme / Test Bahsi: KAPALI"
            if s == "down":
                stake.text = "0"
            elif stake.text.strip() in ("0", "0.0", "0.00"):
                stake.text = str(a.default_stake())
        test.bind(state=on_test)
        box.add_widget(test)
        box.add_widget(mk_label("Maç notu (opsiyonel):", SKY, 12, True))
        note = TextInput(font_size=sp(13), background_color=PANEL, foreground_color=TXT,
                         cursor_color=TXT, size_hint_y=1)
        box.add_widget(note)
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        cancel = mk_button("İPTAL", GREY)
        ok = mk_button("KAYDET", GREEN, (0.06, 0.09, 0.16, 1))
        cancel.bind(on_release=lambda *_: view.dismiss())

        def confirm(*_):
            try:
                val = float(stake.text.strip().replace(",", "."))
                a.place_bet(val, test.state == "down", note.text)
            except ValueError as exc:
                popup("Hata", str(exc) or "Geçerli bir tutar girin.", "error")
                return
            view.dismiss()
            popup("Kaydedildi", "Bahis tracker'a eklendi.")
        ok.bind(on_release=confirm)
        row.add_widget(cancel)
        row.add_widget(ok)
        box.add_widget(row)
        view.add_widget(box)
        view.open()


# ------------------------------------------------------------------ SLATE TARAMA
class ScanScreen(HeaderScreen):
    title = "Slate Tarama"
    DEF_UNDER, DEF_OVER = "230.5 235.5 240.5 245.5", "205.5 210.5 215.5 220.5"

    def __init__(self, nav, **kw):
        super().__init__(nav, **kw)
        self.direction = "UNDER"
        top = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(142), padding=dp(8), spacing=dp(6))
        top.add_widget(mk_label("Baremler (boşlukla ayır, .5 ile bitmeli):", DIM, 11))
        self.lines_in = mk_input(self.DEF_UNDER)
        top.add_widget(self.lines_in)
        row = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(6))
        self.b_under = ToggleButton(text="ALT", group="scandir", state="down", allow_no_selection=False,
                                    background_normal="", background_down="", background_color=(0.2, 0.28, 0.4, 1),
                                    color=RED, bold=True)
        self.b_over = ToggleButton(text="ÜST", group="scandir", allow_no_selection=False,
                                   background_normal="", background_down="", background_color=PANEL,
                                   color=SKY, bold=True)
        self.b_under.bind(on_release=lambda *_: self.set_dir("UNDER"))
        self.b_over.bind(on_release=lambda *_: self.set_dir("OVER"))
        go = mk_button("TARA", VIOLET, (0.06, 0.09, 0.16, 1))
        go.bind(on_release=safe(lambda *_: self.run_scan()))
        for w in (self.b_under, self.b_over, go):
            row.add_widget(w)
        top.add_widget(row)
        self.body.add_widget(top)
        self.list_box = vbox()
        self.body.add_widget(scroll_of(self.list_box))

    def set_dir(self, d):
        self.direction = d
        cur = self.lines_in.text.strip()
        if cur in (self.DEF_UNDER, self.DEF_OVER):
            self.lines_in.text = self.DEF_UNDER if d == "UNDER" else self.DEF_OVER
        self.b_under.background_color = (0.2, 0.28, 0.4, 1) if d == "UNDER" else PANEL
        self.b_over.background_color = (0.2, 0.28, 0.4, 1) if d == "OVER" else PANEL
        safe(self.run_scan)()

    def refresh(self):
        self.run_scan()

    def run_scan(self):
        a = app_logic
        self.list_box.clear_widgets()
        if not a.slate_games:
            self.list_box.add_widget(mk_label("Önce ana ekrandan 'TODAY + UPCOMING' ile günün maçlarını çekin.", AMBER, 13))
            return
        try:
            lines, rows = a.scan_slate(self.lines_in.text, self.direction)
        except ValueError as exc:
            popup("Hata", str(exc), "error")
            return
        side = "Alt" if self.direction == "UNDER" else "Üst"
        for r in rows:
            probs = "   ".join(f"{side} {l:.1f}: {p}" for l, p in zip(lines, r["probs"]))
            col = {"hot": GREEN, "risky": RED}.get(r["tag"], TXT)
            btn = Button(background_normal="", background_color=PANEL, color=col, font_size=sp(12),
                         halign="left", valign="top", size_hint_y=None, height=dp(112), markup=False,
                         text=(f"{r['match']}\n"
                               f"Dinlenme {r['rest']} | Proj {r['proj']} ({r['rng']}) | Tempo {r['tempo']}\n"
                               f"Sinyal: {r['sig']}\n{probs}\nBayrak: {r['flags']}"))
            btn.bind(size=lambda w, s: setattr(w, "text_size", (s[0] - dp(12), s[1] - dp(8))))
            btn.bind(on_release=lambda _b, gi=r["gi"]: self.load_game(gi))
            self.list_box.add_widget(btn)
        self.list_box.add_widget(mk_label("Bir maça dokun: ana ekrana yüklenir.", DIM, 11))

    def load_game(self, gi):
        app_logic.apply_slate_game(gi)
        self.nav("main")


# ------------------------------------------------------------------ TRACKER
class TrackerScreen(HeaderScreen):
    title = "Bet Tracker & Bankroll"

    def __init__(self, nav, **kw):
        super().__init__(nav, **kw)
        self.box = vbox()
        self.body.add_widget(scroll_of(self.box))
        self.sel = None

    def refresh(self):
        a = app_logic
        self.box.clear_widgets()
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(6))
        self.bank_in = mk_input(str(a.bankroll))
        upd = mk_button("Başlangıç kasası", SKY, (0.06, 0.09, 0.16, 1))
        upd.bind(on_release=safe(lambda *_: self._upd_bank()))
        row.add_widget(self.bank_in)
        row.add_widget(upd)
        self.box.add_widget(row)
        st = a.tracker_stats()
        self.box.add_widget(mono_label("\n".join(f"{k:<20}{v}" for k, v in st.items()), TXT, 10))
        if not a.placed_bets:
            self.box.add_widget(mk_label("Henüz kayıtlı bahis yok.", DIM, 12))
        for idx in range(len(a.placed_bets) - 1, -1, -1):
            b = a.placed_bets[idx]
            col = {"Won": GREEN, "Lost": RED}.get(b["status"], TXT)
            btn = Button(background_normal="", background_color=PANEL, color=col, font_size=sp(12),
                         halign="left", valign="top", size_hint_y=None, height=dp(78), text=a.bet_summary_line(idx))
            btn.bind(size=lambda w, s: setattr(w, "text_size", (s[0] - dp(12), s[1] - dp(8))))
            btn.bind(on_release=lambda _b, i=idx: self.bet_menu(i))
            self.box.add_widget(btn)

    def _upd_bank(self):
        try:
            app_logic.set_bankroll(self.bank_in.text)
        except ValueError:
            popup("Hata", "Geçersiz sayı!", "error")
            return
        self.refresh()

    def bet_menu(self, idx):
        a = app_logic
        b = a.placed_bets[idx]
        view = ModalView(size_hint=(0.92, None), height=dp(470), background_color=(0, 0, 0, 0.6))
        box = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        from kivy.graphics import Color, Rectangle
        with box.canvas.before:
            Color(*PANEL)
            rect = Rectangle(pos=box.pos, size=box.size)
        box.bind(pos=lambda w, v: setattr(rect, "pos", v), size=lambda w, v: setattr(rect, "size", v))
        inner = vbox()
        inner.add_widget(mk_label(a.bet_summary_line(idx) + (f"\nNot: {b['note']}" if b.get("note") else ""), TXT, 12))
        box.add_widget(scroll_of(inner))

        def act(fn):
            def _f(*_):
                view.dismiss()
                safe(fn)()
                self.refresh()
            return _f

        for text, col, fn in (
            ("WON olarak işaretle", GREEN, lambda: a.mark_bet(idx, "Won")),
            ("LOST olarak işaretle", RED, lambda: a.mark_bet(idx, "Lost")),
            ("PENDING yap", GREY, lambda: a.mark_bet(idx, "Pending")),
        ):
            bt = mk_button(text, col, (0.06, 0.09, 0.16, 1))
            bt.bind(on_release=act(fn))
            box.add_widget(bt)

        def set_total(*_):
            view.dismiss()

            def ok(val):
                try:
                    a.set_bet_actual_total(idx, val)
                except ValueError:
                    popup("Hata", "Geçerli bir sayı girin!", "error")
                self.refresh()
            ask_text("Gerçek toplam skor", f"{b['match']} (Proj: {b.get('proj_total', 0.0):.1f})",
                     str(b.get("actual_total") or ""), ok)

        def edit_note(*_):
            view.dismiss()
            ask_text("Not düzenle", b["match"], b.get("note", ""),
                     lambda v: (a.set_bet_note(idx, v), self.refresh()), multiline=True)

        b1 = mk_button("Gerçek toplamı gir", SKY, (0.06, 0.09, 0.16, 1))
        b1.bind(on_release=set_total)
        b2 = mk_button("Notu düzenle", SKY, (0.06, 0.09, 0.16, 1))
        b2.bind(on_release=edit_note)
        b3 = mk_button("Bahsi sil", (0.8, 0.2, 0.2, 1))
        b3.bind(on_release=act(lambda: a.delete_bet(idx)))
        b4 = mk_button("Kapat", GREY)
        b4.bind(on_release=lambda *_: view.dismiss())
        for w in (b1, b2, b3, b4):
            box.add_widget(w)
        view.add_widget(box)
        view.open()


# ------------------------------------------------------------------ MAÇ LOGU
class GameLogScreen(HeaderScreen):
    title = "Maç Logu"

    def __init__(self, nav, **kw):
        super().__init__(nav, **kw)
        self.played = True
        self.summary = mk_label("", AMBER, 11, True)
        self.body.add_widget(self.summary)
        tabs = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(4), padding=(dp(6), 0))
        self.t_played = ToggleButton(text="Oynanmış", group="logtab", state="down", allow_no_selection=False,
                                     background_normal="", background_down="", background_color=(0.2, 0.28, 0.4, 1), color=TXT)
        self.t_up = ToggleButton(text="Oynanacak", group="logtab", allow_no_selection=False,
                                 background_normal="", background_down="", background_color=PANEL, color=TXT)
        self.t_played.bind(on_release=lambda *_: self.set_tab(True))
        self.t_up.bind(on_release=lambda *_: self.set_tab(False))
        tabs.add_widget(self.t_played)
        tabs.add_widget(self.t_up)
        self.body.add_widget(tabs)
        self.box = vbox()
        self.body.add_widget(scroll_of(self.box))
        bar = GridLayout(cols=2, size_hint_y=None, height=dp(92), spacing=dp(6), padding=dp(6))
        self.fetch = mk_button("Sonuçları Otomatik Çek", GREEN, (0.06, 0.09, 0.16, 1))
        self.fetch.bind(on_release=safe(lambda *_: self.fetch_results()))
        an = mk_button("Analiz", VIOLET, (0.06, 0.09, 0.16, 1))
        an.bind(on_release=safe(lambda *_: self.show_analysis()))
        m = mk_button("Piyasa Toplamı Gir", SKY, (0.06, 0.09, 0.16, 1))
        m.bind(on_release=lambda *_: self.need_pick("market_total", "Piyasa ana toplamı"))
        g = mk_button("Gerçek Toplam Gir", SKY, (0.06, 0.09, 0.16, 1))
        g.bind(on_release=lambda *_: self.need_pick("actual_total", "Final toplam skor"))
        for w in (m, g, self.fetch, an):
            bar.add_widget(w)
        self.body.add_widget(bar)
        self.selected = None
        self.field_mode = ("market_total", "Piyasa ana toplamı")

    def set_tab(self, played):
        self.played = played
        self.t_played.background_color = (0.2, 0.28, 0.4, 1) if played else PANEL
        self.t_up.background_color = PANEL if played else (0.2, 0.28, 0.4, 1)
        self.refresh()

    def refresh(self):
        a = app_logic
        self.summary.text = a.game_log_summary()
        self.box.clear_widgets()
        rows = a.game_log_rows(self.played)
        if not rows:
            self.box.add_widget(mk_label("Kayıt yok.", DIM, 12))
        for idx, txt, status in rows[:300]:
            col = GREEN if status == "KAZANDI" else (RED if status == "KAYBETTİ" else TXT)
            btn = Button(background_normal="", background_color=PANEL, color=col, font_size=sp(11),
                         halign="left", valign="top", size_hint_y=None, height=dp(82), text=txt)
            btn.bind(size=lambda w, s: setattr(w, "text_size", (s[0] - dp(12), s[1] - dp(8))))
            btn.bind(on_release=lambda _b, i=idx: self.pick(i))
            self.box.add_widget(btn)

    def pick(self, idx):
        a = app_logic
        e = a.game_log[idx]

        def set_field(field, title):
            def ok(val):
                try:
                    a.set_game_value(idx, field, val)
                except ValueError as exc:
                    popup("Hata", str(exc) or "Geçersiz değer", "error")
                self.refresh()
            ask_text(title, f"{e.get('away')} @ {e.get('home')}", "", ok)

        view = ModalView(size_hint=(0.9, None), height=dp(250), background_color=(0, 0, 0, 0.6))
        box = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        from kivy.graphics import Color, Rectangle
        with box.canvas.before:
            Color(*PANEL)
            rect = Rectangle(pos=box.pos, size=box.size)
        box.bind(pos=lambda w, v: setattr(rect, "pos", v), size=lambda w, v: setattr(rect, "size", v))
        box.add_widget(mk_label(f"{e.get('away')} @ {e.get('home')}", AMBER, 13, True))
        b1 = mk_button("Piyasa toplamı gir", SKY, (0.06, 0.09, 0.16, 1))
        b2 = mk_button("Gerçek toplam gir", SKY, (0.06, 0.09, 0.16, 1))
        b3 = mk_button("Kapat", GREY)
        b1.bind(on_release=lambda *_: (view.dismiss(), set_field("market_total", "Piyasa ana toplamı")))
        b2.bind(on_release=lambda *_: (view.dismiss(), set_field("actual_total", "Final toplam skor")))
        b3.bind(on_release=lambda *_: view.dismiss())
        for w in (b1, b2, b3):
            box.add_widget(w)
        view.add_widget(box)
        view.open()

    def need_pick(self, field, title):
        popup("Bilgi", "Listeden bir maça dokun; açılan menüden piyasa veya gerçek toplamı girebilirsin.")

    def fetch_results(self):
        self.fetch.disabled = True
        self.fetch.text = "ÇEKİLİYOR..."

        def done(msg):
            self.fetch.disabled = False
            self.fetch.text = "Sonuçları Otomatik Çek"
            self.refresh()
            popup("Maç Logu", msg)
        app_logic.fetch_results_async(done)

    def show_analysis(self):
        popup("Maç Logu Analizi", app_logic.game_log_analysis_text())


# ------------------------------------------------------------------ ARŞİV
class ArchiveScreen(HeaderScreen):
    title = "Maç Arşivi"

    def __init__(self, nav, **kw):
        super().__init__(nav, **kw)
        top = GridLayout(cols=2, size_hint_y=None, height=dp(100), padding=dp(6), spacing=dp(6))
        self.res = mk_spinner("Hepsi", ["Hepsi", "KAZANDI", "KAYBETTİ", "BEKLİYOR", "PİYASA YOK"])
        self.risk = mk_spinner("Hepsi", ["Hepsi", "DÜŞÜK", "ORTA", "YÜKSEK"])
        self.needle = mk_input("", "Tarih/takım içerir")
        self.thr = mk_input("15", "KAZANDI eşiği (puan)")
        for w in (self.res, self.risk, self.needle, self.thr):
            top.add_widget(w)
        self.body.add_widget(top)
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(6), padding=(dp(6), 0))
        ap = mk_button("UYGULA", SKY, (0.06, 0.09, 0.16, 1))
        ap.bind(on_release=safe(lambda *_: self.refresh()))
        ex = mk_button("CSV'YE AKTAR", GREEN, (0.06, 0.09, 0.16, 1))
        ex.bind(on_release=safe(lambda *_: self.export()))
        row.add_widget(ap)
        row.add_widget(ex)
        self.body.add_widget(row)
        self.box = vbox()
        self.body.add_widget(scroll_of(self.box))
        self.rows = []

    def _thr(self):
        try:
            return float(self.thr.text.replace(",", "."))
        except ValueError:
            return _core.DROUGHT_DROP

    def refresh(self):
        summary, lines, self.rows = app_logic.archive_view(self.res.text, self.risk.text, self.needle.text, self._thr())
        self.box.clear_widgets()
        self.box.add_widget(mono_label(summary, TXT, 9))
        for status, txt in lines:
            col = GREEN if status == "KAZANDI" else (RED if status == "KAYBETTİ" else TXT)
            self.box.add_widget(mk_label(txt, col, 11))

    def export(self):
        path = app_logic.archive_export(self.rows, self._thr())
        popup("Arşiv", f"{len(self.rows)} maç CSV'ye aktarıldı:\n{path}")


# ------------------------------------------------------------------ ANALİZ
class AnalysisScreen(HeaderScreen):
    title = "Model-Piyasa & Kalibrasyon"

    def __init__(self, nav, **kw):
        super().__init__(nav, **kw)
        self.box = vbox()
        self.body.add_widget(scroll_of(self.box))

    def refresh(self):
        self.box.clear_widgets()
        self.box.add_widget(mono_label(app_logic.analysis_text(), TXT, 9))


# ------------------------------------------------------------------ UYGULAMA
class NBAApp(App):
    title = "NBA Monte Carlo Pro"

    def build(self):
        global app_logic
        import shim
        shim.set_main_thread_runner(lambda fn, delay: Clock.schedule_once(lambda dt: fn(), delay))
        shim.messagebox.hook = lambda kind, title, msg: Clock.schedule_once(
            lambda dt: popup(title, msg, kind), 0)
        app_logic = _core.NBABetApp()
        self.sm = ScreenManager(transition=NoTransition())
        nav = lambda name: setattr(self.sm, "current", name)
        self.sm.add_widget(IntroScreen(nav, name="intro"))
        for name, cls in (("main", MainScreen), ("scan", ScanScreen), ("tracker", TrackerScreen),
                          ("gamelog", GameLogScreen), ("archive", ArchiveScreen), ("analysis", AnalysisScreen)):
            scr = cls(nav, name=name)
            self.sm.add_widget(scr)
        Window.bind(on_keyboard=self._on_key)
        self.sm.current = "intro"
        Clock.schedule_once(lambda dt: app_logic._start_deferred_archive_sync(), 1.0)
        Clock.schedule_once(lambda dt: app_logic.start_startup_pipeline(), 0.6)
        return self.sm

    def _on_key(self, window, key, *args):
        if key == 27 and self.sm.current != "main":   # Android geri tuşu
            self.sm.current = "main"
            return True
        return False


def _prepare_data_dir():
    """Android'de yazılabilir klasörü ayarla; core import edilmeden ÖNCE çalışmalı."""
    base = None
    try:
        from android.storage import app_storage_path   # type: ignore
        base = app_storage_path()
    except Exception:
        base = os.path.join(os.path.expanduser("~"), ".nba_monte_carlo_pro")
    os.makedirs(base, exist_ok=True)
    os.environ["LOCALAPPDATA"] = base
    os.chdir(base)
    return base


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    _prepare_data_dir()
    import core as _core
    NBAApp().run()
