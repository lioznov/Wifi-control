"""Общее оформление панели преподавателя."""

import tkinter as tk
from collections import deque
import customtkinter as ctk
import win32api
import win32con
import win32gui
from PIL import Image, ImageDraw, ImageTk


NIGHT = "#f5f2fb"
PANEL = "#ffffff"
RIM = "#e2d9ef"
MUTED = "#675d79"
INK = "#f8f6fc"
ACCENT = "#67439a"
TEXT = "#302243"
SIDEBAR = "#31204d"
SIDEBAR_ACTIVE = "#7554a4"


def apply_theme():
    theme = ctk.ThemeManager.theme
    theme["CTk"].update(fg_color=NIGHT)
    theme["CTkLabel"].update(text_color=TEXT)
    theme["CTkButton"].update(fg_color=ACCENT, hover_color="#513479",
                              corner_radius=8, text_color="#ffffff", text_color_disabled="#e0d7ee")
    theme["CTkEntry"].update(fg_color=INK, border_color=RIM, border_width=1,
                            corner_radius=8, text_color=TEXT, placeholder_text_color=MUTED)
    theme["CTkOptionMenu"].update(fg_color="#eee8f7", button_color="#e0d5f0",
                                  button_hover_color="#d2c0e8", text_color=TEXT,
                                  text_color_disabled=MUTED, corner_radius=8)
    theme["DropdownMenu"].update(fg_color=PANEL, hover_color="#eee8f7", text_color=TEXT)
    theme["CTkTextbox"].update(fg_color=INK, border_color=RIM, border_width=1, text_color=TEXT)


def card(parent):
    return ctk.CTkFrame(parent, fg_color=PANEL, border_color=RIM, border_width=1, corner_radius=14)


def status_line(parent, text, *, two_lines=False, **pack_options):
    """Отвести статусу постоянную высоту, даже если сообщение стало длиннее."""
    slot = ctk.CTkFrame(parent, fg_color="transparent", height=40 if two_lines else 28)
    slot.pack(fill="x", **pack_options)
    label = ctk.CTkLabel(slot, text=text, text_color=MUTED, anchor="nw", justify="left")
    label.place(x=0, rely=0.1, relwidth=1, relheight=0.9)
    if two_lines:
        slot.bind("<Configure>", lambda event: label.configure(
            wraplength=max(1, slot._reverse_widget_scaling(event.width))))
    return label


class CornerNotifications:
    """Короткие уведомления над окнами, которые не забирают фокус."""

    def __init__(self, parent):
        self.parent = parent
        self.events = deque(maxlen=3)
        self.count = 0
        self.show_job = None
        self.hide_job = None
        self.window = tk.Toplevel(parent, takefocus=False)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.configure(bg=RIM)
        panel = tk.Frame(self.window, bg=PANEL, padx=14, pady=9)
        panel.pack(fill="both", expand=True, padx=1, pady=1)
        self.heading = tk.Label(panel, text="Уведомления класса", bg=PANEL, fg=TEXT,
                                font=("Segoe UI", 11, "bold"), anchor="w")
        self.heading.pack(fill="x", pady=(0, 4))
        self.body = tk.Label(panel, bg=PANEL, fg=MUTED, anchor="w", justify="left",
                             font=("Segoe UI", 10), wraplength=parent._apply_window_scaling(310))
        self.body.pack(fill="x")
        self.window.update_idletasks()
        self.hwnd = win32gui.GetAncestor(self.window.winfo_id(), win32con.GA_ROOT)
        style = win32gui.GetWindowLong(self.hwnd, win32con.GWL_EXSTYLE)
        win32gui.SetWindowLong(self.hwnd, win32con.GWL_EXSTYLE,
                               style | win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW)

    def post(self, message):
        text = " ".join(message.split())
        self.events.append(text if len(text) <= 132 else text[:131] + "…")
        self.count += 1
        if self.hide_job is not None:
            self.parent.after_cancel(self.hide_job)
            self.hide_job = None
        if self.show_job is None:
            self.show_job = self.parent.after(180, self._show)

    def _show(self):
        self.show_job = None
        title = "Уведомления класса"
        if self.count > len(self.events):
            title += f" · ещё {self.count - len(self.events)} в списке"
        self.heading.configure(text=title)
        self.body.configure(text="\n".join(reversed(self.events)))
        self.window.deiconify()
        self.window.update_idletasks()
        parent_hwnd = win32gui.GetAncestor(self.parent.winfo_id(), win32con.GA_ROOT)
        monitor = win32api.MonitorFromWindow(parent_hwnd, win32con.MONITOR_DEFAULTTONEAREST)
        _, _, right, bottom = win32api.GetMonitorInfo(monitor)["Work"]
        margin = self.parent._apply_window_scaling(16)
        left, top, current_right, current_bottom = win32gui.GetWindowRect(self.hwnd)
        x = right - (current_right - left) - margin
        y = bottom - (current_bottom - top) - margin
        win32gui.SetWindowPos(self.hwnd, win32con.HWND_TOPMOST, x, y, 0, 0,
                              win32con.SWP_NOACTIVATE | win32con.SWP_NOSIZE)
        self.hide_job = self.parent.after(6000, self._hide)

    def _hide(self):
        self.hide_job = None
        self.window.withdraw()
        self.events.clear()
        self.count = 0


def scroll_list(tree):
    """Подключить скруглённый ползунок, видимый только у длинного списка."""
    frame = tree.master
    frame.grid_rowconfigure(0, weight=1)
    frame.grid_columnconfigure(0, weight=1)
    tree.grid(row=0, column=0, sticky="nsew")
    bar = ctk.CTkScrollbar(frame, orientation="vertical", command=tree.yview,
                           width=14, height=0, corner_radius=7, border_spacing=3,
                           fg_color=INK, button_color="#b2a0c9", button_hover_color="#8567ac")

    def sync(first, last):
        first, last = float(first), float(last)
        bar.set(first, last)
        if first > 0 or last < 1:
            if not bar.winfo_manager():
                bar.grid(row=0, column=1, sticky="ns", padx=(3, 0))
        elif bar.winfo_manager():
            bar.grid_remove()

    tree.configure(yscrollcommand=sync)
    return bar


def sync_rows(tree, rows):
    """Обновить только строки, у которых реально изменился текст или значок."""
    old_ids = set(tree.get_children())
    removed = old_ids - rows.keys()
    if removed:
        tree.delete(*removed)
    for row_id, (title, icon) in rows.items():
        if row_id not in old_ids:
            tree.insert("", "end", iid=row_id, text=title, image=icon or "")
            continue
        row = tree.item(row_id)
        current_image = tuple(row["image"])
        desired_image = (str(icon),) if icon else ()
        if row["text"] != title or current_image != desired_image:
            tree.item(row_id, text=title, image=icon or "")


def _tab_icon(shape):
    image = Image.new("RGBA", (48, 48))
    draw = ImageDraw.Draw(image)
    line = "#f3eafa"
    if shape == "monitor":
        draw.rounded_rectangle((4, 7, 44, 34), 5, outline=line, width=3)
        draw.line((24, 35, 24, 41), fill=line, width=3)
        draw.line((14, 41, 34, 41), fill=line, width=3)
    elif shape == "apps":
        for x in (5, 26):
            for y in (5, 26):
                draw.rounded_rectangle((x, y, x+15, y+15), 4, outline=line, width=3)
    elif shape == "rules":
        for y, x in ((14, 17), (34, 31)):
            draw.line((4, y, 44, y), fill=line, width=3)
            draw.ellipse((x-5, y-5, x+5, y+5), fill=line)
    else:
        draw.arc((9, 4, 39, 38), 180, 360, fill=line, width=3)
        draw.line((9, 22, 9, 34, 39, 34, 39, 22), fill=line, width=3)
        draw.ellipse((21, 38, 27, 44), fill=line)
    return image


def _page_banner(parent):
    canvas = tk.Canvas(parent, bg=NIGHT, borderwidth=0, highlightthickness=0,
                       height=round(parent._apply_widget_scaling(66)))
    canvas.pack(fill="x", pady=(0, 5))
    background = canvas.create_image(0, 0, anchor="nw")
    heading = canvas.create_text(20, 0, fill=TEXT, anchor="w", font=("Segoe UI", 19, "bold"))
    colors = ((242, 229, 255), (215, 196, 246), (255, 231, 148))
    source = Image.new("RGB", (256, 64))
    pixels = []
    for y in range(64):
        for x in range(256):
            position = 1.65 * x / 255 + .35 * (1 - y / 63)
            index = min(1, int(position))
            t = position - index
            blend = t * t * (3 - 2 * t)
            pixels.append(tuple(round(a + (b - a) * blend) for a, b in zip(colors[index], colors[index + 1])))
    source.putdata(pixels)

    def draw(event):
        width, height = event.width, event.height
        if width < 2 or height < 2:
            return
        surface = source.resize((width, height), Image.Resampling.BICUBIC)
        mask = Image.new("L", (width * 3, height * 3))
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, width * 3 - 1, height * 3 - 1), radius=42, fill=255)
        surface.putalpha(mask.resize((width, height), Image.Resampling.LANCZOS))
        canvas.gradient_image = ImageTk.PhotoImage(surface, master=canvas)
        canvas.itemconfigure(background, image=canvas.gradient_image)
        canvas.coords(heading, parent._apply_widget_scaling(18), height / 2)

    canvas.bind("<Configure>", draw)
    return lambda title: canvas.itemconfigure(heading, text=title)


def _sidebar_menu(parent, labels, select):
    """Нарисовать фон и пункты меню на одной поверхности."""
    width = 208
    sidebar = ctk.CTkFrame(parent, fg_color=SIDEBAR, corner_radius=0, width=208)
    sidebar.pack(side="left", fill="y")
    sidebar.pack_propagate(False)
    canvas = tk.Canvas(sidebar, bg=SIDEBAR, bd=0, highlightthickness=0, takefocus=True)
    canvas.pack(fill="both", expand=True)
    backdrop = canvas.create_image(0, 0, anchor="nw")
    brand = canvas.create_text(0, 0, text="Класс", anchor="w", fill="#ffffff", font=("Segoe UI", 18, "bold"))
    subtitle = canvas.create_text(0, 0, text="Панель преподавателя", anchor="w", fill="#ded0ef", font=("Segoe UI", 10))
    icons = [_tab_icon(shape) for shape in ("monitor", "apps", "rules", "alerts", "apps")]
    rows = [
        (canvas.create_image(0, 0, anchor="nw"), canvas.create_image(0, 0, anchor="w"),
         canvas.create_text(0, 0, text=label, anchor="w", fill="#eee5f8", font=("Segoe UI", 11)))
        for label in labels
    ]
    stops = ((45, 29, 74), (79, 49, 115), (112, 80, 145))
    gradient = Image.new("RGB", (1, 256))
    colors = []
    for y in range(256):
        segment, step = divmod(y, 128)
        colors.append(tuple(round(a + (b - a) * step / 127) for a, b in zip(stops[segment], stops[segment + 1])))
    gradient.putdata(colors)

    active = 0
    hovered = None
    scale = 1
    row_images = {}
    icon_images = []

    def highlight():
        for index, (row, _, text) in enumerate(rows):
            image = row_images.get("focus" if canvas.focus_get() == canvas else "active") if index == active else (
                row_images.get("hover") if index == hovered else None
            )
            canvas.itemconfigure(row, image=image or '')
            canvas.itemconfigure(text, fill="#ffffff" if index == active else "#eee5f8")

    def draw(event):
        nonlocal scale, icon_images
        scale = event.width / width
        if event.width < 2 or event.height < 2:
            return
        canvas.sidebar_image = ImageTk.PhotoImage(gradient.resize((event.width, event.height),
                                                                  Image.Resampling.BILINEAR), master=canvas)
        canvas.itemconfigure(backdrop, image=canvas.sidebar_image)
        canvas.coords(brand, 20 * scale, 37 * scale)
        canvas.coords(subtitle, 20 * scale, 65 * scale)
        for key, fill, outline in (("active", SIDEBAR_ACTIVE, None), ("hover", "#573b79", None),
                                  ("focus", SIDEBAR_ACTIVE, "#f5d875")):
            w, h = round(188 * scale), round(40 * scale)
            tile = Image.new("RGBA", (w * 3, h * 3))
            ImageDraw.Draw(tile).rounded_rectangle((0, 0, w * 3 - 1, h * 3 - 1),
                                                  radius=round(24 * scale), fill=fill, outline=outline, width=3)
            row_images[key] = ImageTk.PhotoImage(tile.resize((w, h), Image.Resampling.LANCZOS), master=canvas)
        size = round(19 * scale)
        icon_images = [ImageTk.PhotoImage(icon.resize((size, size), Image.Resampling.LANCZOS), master=canvas)
                       for icon in icons]
        for index, (row, icon, text) in enumerate(rows):
            y = (103 + index * 46) * scale
            canvas.coords(row, 10 * scale, y)
            canvas.coords(icon, 21 * scale, y + 20 * scale)
            canvas.coords(text, 46 * scale, y + 20 * scale)
            canvas.itemconfigure(icon, image=icon_images[index])
        highlight()

    def hit(event):
        if not 10 <= event.x / scale < 198:
            return None
        row, offset = divmod(event.y / scale - 103, 46)
        return int(row) if 0 <= row < len(labels) and offset < 40 else None

    def hover(event):
        nonlocal hovered
        target = hit(event) if event.type != tk.EventType.Leave else None
        if target != hovered:
            hovered = target
            canvas.configure(cursor="hand2" if hovered is not None else "")
            highlight()

    def click(event):
        index = hit(event)
        if index is not None:
            canvas.focus_set()
            select(index)

    def select_relative(offset):
        select((active + offset) % len(labels))
        return 'break'

    def mark_active(index):
        nonlocal active
        active = index
        highlight()

    canvas.bind("<Configure>", draw)
    canvas.bind("<Motion>", hover)
    canvas.bind("<Leave>", hover)
    canvas.bind("<Button-1>", click)
    canvas.bind("<FocusIn>", lambda event: highlight())
    canvas.bind("<FocusOut>", lambda event: highlight())
    canvas.bind("<Up>", lambda event: select_relative(-1))
    canvas.bind("<Down>", lambda event: select_relative(1))
    return mark_active


def navigation(parent, labels):
    """Боковое меню и область страниц, которые сохраняют своё состояние."""
    mark_active = _sidebar_menu(parent, labels, lambda index: select(index))
    workspace = ctk.CTkFrame(parent, fg_color=NIGHT)
    workspace.pack(side="left", fill="both", expand=True, padx=20, pady=14)
    set_title = _page_banner(workspace)
    pages = [ctk.CTkFrame(workspace, fg_color=NIGHT) for _ in labels]
    active_index = None

    def select(index):
        nonlocal active_index
        if active_index is not None and active_index != index:
            pages[active_index].pack_forget()
        active_index = index
        set_title(labels[index])
        mark_active(index)
        pages[index].pack(fill="both", expand=True, pady=(8, 0))
        on_show = getattr(pages[index], "on_show", None)
        if on_show:
            on_show()

    parent.show_page = select
    select(0)
    return workspace, pages
