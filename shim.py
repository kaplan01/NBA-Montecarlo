"""tkinter yerine geçen, arayüzden bağımsız (headless) küçük widget vekilleri.

Orijinal masaüstü kodu `self.line_entry.get()`, `self.status_lbl.config(text=...)`,
`self.root.after(0, fn)` gibi çağrılar yapar. Bu sınıflar aynı arayüzü sunar;
Kivy arayüzü (main.py) bunlara dinleyici (listener) bağlayarak ekranı günceller.
"""
import threading

NORMAL = "normal"
DISABLED = "disabled"
END = "end"

_main_thread_runner = None   # main.py tarafından Kivy Clock ile doldurulur


def set_main_thread_runner(fn):
    global _main_thread_runner
    _main_thread_runner = fn


class Proxy:
    def __init__(self, **props):
        self.props = dict(props)
        self.listeners = []

    def listen(self, fn):
        self.listeners.append(fn)
        fn(self.props)

    def _fire(self):
        for fn in list(self.listeners):
            try:
                fn(self.props)
            except Exception as exc:   # arayüz hatası modeli bozmasın
                print("listener hatası:", exc)

    def config(self, **kw):
        self.props.update(kw)
        self._fire()

    configure = config

    def __setitem__(self, key, value):
        self.props[key] = value
        self._fire()

    def __getitem__(self, key):
        return self.props.get(key)


class Var:
    def __init__(self, value=""):
        self._v = value
        self.listeners = []

    def get(self):
        return self._v

    def set(self, value):
        if value == self._v:
            return
        self._v = value
        for fn in list(self.listeners):
            try:
                fn(value)
            except Exception as exc:
                print("var listener hatası:", exc)

    def listen(self, fn):
        self.listeners.append(fn)
        fn(self._v)


class Entry(Proxy):
    """tk.Entry benzeri: get/insert/delete + state config."""
    def __init__(self, value="", state=NORMAL):
        super().__init__(state=state)
        self.var = Var(str(value))

    def get(self):
        return str(self.var.get())

    def insert(self, index, text):
        self.var.set(str(text))

    def delete(self, first=0, last=None):
        self.var.set("")


class StringVar(Var):
    pass


class BooleanVar(Var):
    def __init__(self, value=False):
        super().__init__(bool(value))


class Combo(Proxy):
    """ttk.Combobox benzeri: ["values"], current(i), current()."""
    def __init__(self, var, values=()):
        super().__init__(values=list(values))
        self.var = var

    def current(self, idx=None):
        vals = list(self.props.get("values") or [])
        if idx is None:
            try:
                return vals.index(self.var.get())
            except ValueError:
                return -1
        if 0 <= idx < len(vals):
            self.var.set(vals[idx])
        return None


class TextBuf(Proxy):
    """tk.Text benzeri çıktı alanı."""
    def __init__(self, initial=""):
        super().__init__(state=NORMAL)
        self.text = initial
        self.text_listeners = []

    def listen_text(self, fn):
        self.text_listeners.append(fn)
        fn(self.text)

    def _changed(self):
        for fn in list(self.text_listeners):
            try:
                fn(self.text)
            except Exception as exc:
                print("text listener hatası:", exc)

    def insert(self, index, text):
        self.text += str(text)
        self._changed()

    def delete(self, first="1.0", last=END):
        self.text = ""
        self._changed()

    def see(self, index):
        pass

    def get(self, first="1.0", last=END):
        return self.text


class Root:
    """tk.Tk().after(...) yerine: ana iş parçacığında çalıştırır."""
    def after(self, ms, fn):
        runner = _main_thread_runner
        if runner is None:
            t = threading.Timer(ms / 1000.0, fn)
            t.daemon = True
            t.start()
        else:
            runner(fn, ms / 1000.0)


class _MessageBox:
    hook = None   # main.py: hook(kind, title, message)

    def _send(self, kind, title, message):
        if self.hook:
            self.hook(kind, str(title), str(message))
        else:
            print(f"[{kind}] {title}: {message}")

    def showinfo(self, title, message, **kw):
        self._send("info", title, message)

    def showwarning(self, title, message, **kw):
        self._send("warning", title, message)

    def showerror(self, title, message, **kw):
        self._send("error", title, message)

    def askyesno(self, title, message, **kw):
        self._send("warning", title, message)
        return True


messagebox = _MessageBox()
