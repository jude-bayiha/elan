"""Optional native window. The engine works independently of GTK."""
from pathlib import Path
from threading import Event, Thread

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk, Pango

from . import APP_ID
from .cli import number, size
from .engine import MAX_STREAMS, STANDARD_MAX, Cancelled, DownloadError, download, filename


def _icon_button(icon, name, action):
    button = Gtk.Button(icon_name=icon, tooltip_text=name, valign=Gtk.Align.CENTER)
    button.add_css_class("flat")
    button.connect("clicked", action)
    return button


class Window(Adw.ApplicationWindow):
    def __init__(self, app, url, limit):
        super().__init__(application=app, title="Élan", default_width=520, resizable=True)
        self.cancel = None
        self.closing = False
        self.result = None
        default = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
        self.directory = Path(default or Path.home())
        if not self.directory.is_dir():
            self.directory = Path.home()

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="Élan"))
        toolbar.add_top_bar(header)
        self.overlay = Adw.ToastOverlay()
        self.overlay.set_child(toolbar)
        self.set_content(self.overlay)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18,
                      margin_start=22, margin_end=22, margin_top=6, margin_bottom=22)
        toolbar.set_content(Adw.Clamp(child=box, maximum_size=560))
        self.settings = Adw.PreferencesGroup()
        box.append(self.settings)
        self.entry = Adw.EntryRow(title="Lien direct HTTP ou HTTPS", text=url)
        self.entry.set_input_purpose(Gtk.InputPurpose.URL)
        self.entry.add_suffix(_icon_button("edit-paste-symbolic", "Coller le lien", self.paste))
        self.entry.connect("entry-activated", lambda *_: self.start())
        self.settings.add(self.entry)

        self.folder = Adw.ActionRow(title="Enregistrer dans", subtitle=str(self.directory),
                                    activatable=True, use_markup=False, subtitle_lines=1)
        self.folder.add_prefix(Gtk.Image(icon_name="folder-symbolic"))
        self.folder.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        self.folder.connect("activated", self.choose_folder)
        self.settings.add(self.folder)
        self.limit = Adw.SpinRow.new_with_range(1, MAX_STREAMS, 1)
        self.limit.set_title("Connexions simultanées")
        self.limit.set_subtitle(f"Plafond adaptatif. Mode expérimental au-delà de {STANDARD_MAX}.")
        self.limit.set_value(limit)
        self.settings.add(self.limit)

        self.info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7, visible=False)
        box.append(self.info)
        self.name = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE, max_width_chars=40)
        self.name.add_css_class("heading")
        self.info.append(self.name)
        self.bar = Gtk.ProgressBar()
        self.info.append(self.bar)
        self.status = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                                max_width_chars=52)
        self.status.add_css_class("dim-label")
        self.info.append(self.status)
        self.actions = Gtk.Box(spacing=8)
        box.append(self.actions)
        self.open_button = _icon_button("folder-open-symbolic", "Ouvrir le dossier", self.open_folder)
        self.copy_button = _icon_button("edit-copy-symbolic", "Copier le SHA-256", self.copy_hash)
        self.actions.append(self.open_button)
        self.actions.append(self.copy_button)
        self.main_button = Gtk.Button(label="Télécharger", hexpand=True)
        self.main_button.add_css_class("pill")
        self.main_button.add_css_class("suggested-action")
        self.main_button.connect("clicked", self.activate)
        self.actions.append(self.main_button)
        self.entry.connect("changed", self.reset)
        self.connect("close-request", self.close_request)
        self.reset()
        self.entry.grab_focus()

    def reset(self, *_):
        if self.cancel is None:
            self.info.set_visible(False)
            self.open_button.set_visible(False)
            self.copy_button.set_visible(False)
            self.main_button.set_label("Télécharger")
            self.main_button.set_sensitive(bool(self.entry.get_text().strip()))

    def toast(self, text):
        self.overlay.add_toast(Adw.Toast(title=text, timeout=3))

    def paste(self, *_):
        def read(clipboard, result):
            try:
                self.entry.set_text((clipboard.read_text_finish(result) or "").strip())
            except GLib.Error:
                self.toast("Impossible de lire le presse-papiers.")
        self.get_clipboard().read_text_async(None, read)

    def choose_folder(self, *_):
        def selected(dialog, result):
            try:
                path = dialog.select_folder_finish(result).get_path()
                if path:
                    self.directory = Path(path)
                    self.folder.set_subtitle(path)
                    self.reset()
                else:
                    self.toast("Choisis un dossier local.")
            except GLib.Error:
                return
        picker = Gtk.FileDialog(title="Dossier de destination",
                                initial_folder=Gio.File.new_for_path(str(self.directory)))
        picker.select_folder(self, None, selected)

    def copy_hash(self, *_):
        self.get_clipboard().set(self.result.sha256)
        self.toast("Empreinte SHA-256 copiée.")

    def open_folder(self, *_):
        try:
            Gio.AppInfo.launch_default_for_uri(self.result.path.parent.as_uri(), None)
        except GLib.Error:
            self.toast("Impossible d’ouvrir le dossier.")

    def activate(self, *_):
        if self.cancel is None:
            self.start()
        else:
            self.cancel.set()
            self.main_button.set_sensitive(False)
            self.main_button.set_label("Annulation…")

    def close_request(self, *_):
        if self.cancel is None:
            return False
        self.closing = True
        self.activate()
        return True

    def start(self):
        if self.cancel is not None:
            return
        url = self.entry.get_text().strip()
        try:
            path = self.directory / filename(url)
        except DownloadError as err:
            self.toast(str(err))
            return
        source = path
        n = 1
        while path.exists() or path.is_symlink():
            path = source.with_name(f"{source.stem} ({n}){source.suffix}")
            n += 1
        limit = int(self.limit.get_value())
        self.reset()
        self.result = None
        self.cancel = Event()
        self.settings.set_sensitive(False)
        self.name.set_text(path.name)
        self.info.set_visible(True)
        self.bar.set_fraction(0)
        self.bar.set_visible(True)
        self.status.set_text("Connexion…")
        self.main_button.set_label("Annuler")
        self.main_button.remove_css_class("suggested-action")
        self.main_button.add_css_class("destructive-action")

        def run():
            try:
                result = download(url, path, limit=limit, cancel=self.cancel,
                                  progress=lambda p: GLib.idle_add(self.update, p))
                GLib.idle_add(self.finish, result, None)
            except (DownloadError, OSError, ValueError) as err:
                GLib.idle_add(self.finish, None, err)
        Thread(target=run, name="elan-download").start()

    def update(self, p):
        if self.cancel is None or self.cancel.is_set():
            return
        if p.total:
            self.bar.set_fraction(min(1, p.done / p.total))
            portion = f"{p.done * 100 / p.total:.0f} %   ·   {size(p.done)} sur {size(p.total)}"
        else:
            self.bar.pulse()
            portion = size(p.done)
        if p.active and p.done:
            self.status.set_text(f"{portion}\n{number(p.rate * 8e-6)} Mbit/s   ·   {p.active} flux")
        else:
            self.status.set_text(p.phase + "…")

    def finish(self, result, error):
        self.cancel = None
        if self.closing:
            self.close()
            return
        self.result = result
        self.main_button.remove_css_class("destructive-action")
        self.main_button.add_css_class("suggested-action")
        self.settings.set_sensitive(True)
        self.main_button.set_sensitive(True)
        if error:
            self.main_button.set_label("Réessayer")
            self.status.set_text(str(error))
            self.bar.set_visible(False)
            if isinstance(error, Cancelled):
                self.reset()
                self.toast("Transfert annulé.")
            return
        self.open_button.set_visible(True)
        self.copy_button.set_visible(True)
        self.bar.set_fraction(1)
        self.main_button.set_label("Télécharger à nouveau")
        detail = f"Pic de {result.peak} flux" if not result.fallback else result.fallback
        self.status.set_text(f"Terminé en {number(result.seconds)} s   ·   {size(result.size)}\n"
                             f"{number(result.mbps)} Mbit/s   ·   {detail}")


def launch(url, limit):
    GLib.set_application_name("Élan")
    app = Adw.Application(application_id=APP_ID,
                          flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.connect("activate", lambda a: Window(a, url, limit).present())
    return app.run([])
