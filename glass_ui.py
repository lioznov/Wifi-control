"""Общее оформление окон класса. Все размеры виджетов задаёт CustomTkinter."""

import math
import tkinter as tk

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk


NIGHT = "#0c0c0d"
PANEL = "#19191b"
RIM = "#3c3533"
MUTED = "#bfb3ae"
INK = "#101011"
ACCENT = "#d94118"


def apply_theme():
    """Настроить общие цвета до создания виджетов."""
    theme = ctk.ThemeManager.theme
    theme["CTk"].update(fg_color=NIGHT)
    theme["CTkButton"].update(fg_color=ACCENT, hover_color="#f05a29",
                             border_width=0, border_color="#e65c35",
                             corner_radius=9, text_color="#ffffff", text_color_disabled="#ae9e99")
    theme["CTkEntry"].update(fg_color=INK, border_color=RIM, border_width=1,
                            corner_radius=8, text_color="#f9f4f0", placeholder_text_color="#a79a94")
    theme["CTkOptionMenu"].update(fg_color="#282322", button_color="#9e341d",
                                 button_hover_color=ACCENT, corner_radius=10)
    theme["DropdownMenu"].update(fg_color=PANEL, hover_color="#693222", text_color="#faf5f2")
    theme["CTkTextbox"].update(fg_color=INK, border_color=RIM, border_width=1)


def card(parent):
    return ctk.CTkFrame(parent, fg_color=PANEL, border_color=RIM, border_width=1, corner_radius=10)


def _glass_surface():
    """Плавное медно-оранжевое свечение на графитовом фоне."""
    width, height = 900, 180
    image = Image.new("RGB", (width, height))
    pixels = []
    for y in range(height):
        v = y / height
        for x in range(width):
            u = x / width
            glow = math.exp(-((u - .85) / .32) ** 2 - ((v - .9) / .85) ** 2)
            pixels.append((int(22 + 139*glow), int(19 + 44*glow), int(19 + 16*glow)))
    image.putdata(pixels)
    return image


def scroll_list(tree):
    """Подключить скруглённый ползунок, видимый только у длинного списка."""
    frame = tree.master
    frame.grid_rowconfigure(0, weight=1)
    frame.grid_columnconfigure(0, weight=1)
    tree.grid(row=0, column=0, sticky="nsew")
    bar = ctk.CTkScrollbar(frame, orientation="vertical", command=tree.yview,
                           width=14, height=0, corner_radius=7, border_spacing=3,
                           fg_color=INK, button_color="#8b5545", button_hover_color="#e15a32")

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


def _tab_icon(shape):
    image = Image.new("RGBA", (48, 48))
    draw = ImageDraw.Draw(image)
    line = "#f2e7df"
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
    return ctk.CTkImage(light_image=image, size=(19, 19))


def _network_logo(size):
    """Иконка соединения с тонкими линиями и сглаженными краями."""
    scale = 4
    image = Image.new('RGBA', (size * scale, size * scale))
    draw = ImageDraw.Draw(image)

    def box(coords):
        return tuple(round(value * size * scale / 48) for value in coords)

    draw.rounded_rectangle(box((1, 1, 47, 47)), radius=round(11 * size * scale / 48),
                           fill='#291c18', outline='#a13c21', width=max(1, round(size * scale / 48)))
    draw.arc(box((10, 13, 38, 37)), start=220, end=320, fill='#ffaf83', width=max(1, round(3 * size * scale / 48)))
    draw.arc(box((16, 20, 32, 33)), start=220, end=320, fill='#ffdfca', width=max(1, round(3 * size * scale / 48)))
    draw.ellipse(box((22, 30, 26, 34)), fill='#fff4eb')
    return image.resize((size, size), Image.Resampling.LANCZOS)


def navigation(parent, labels):
    """Создать навигацию и страницы один раз, сохраняя выбор в списках."""
    rail = ctk.CTkFrame(parent, fg_color=INK, border_width=1, border_color=RIM, corner_radius=9)
    rail.pack(fill="x", pady=(0, 10))
    pages = [ctk.CTkFrame(parent, fg_color=NIGHT) for _ in labels]
    buttons = []

    def select(index):
        for i, (button, page) in enumerate(zip(buttons, pages)):
            active = i == index
            button.configure(fg_color=ACCENT if active else INK,
                             border_width=1 if active else 0, text_color="#ffffff" if active else MUTED,
                             hover_color="#ef5728" if active else PANEL)
            if active:
                page.pack(fill="both", expand=True)
            else:
                page.pack_forget()

    parent.show_page = select

    for i, (label, shape) in enumerate(zip(labels, ("monitor", "apps", "rules", "alerts", "apps"))):
        rail.grid_columnconfigure(i, weight=1, uniform="tabs")
        button = ctk.CTkButton(rail, text=label, image=_tab_icon(shape), compound="left",
                               font=ctk.CTkFont(size=12, weight="bold"), width=0, height=38,
                               corner_radius=8, border_color="#f2734d", command=lambda i=i: select(i))
        button.grid(row=0, column=i, sticky="ew", padx=5, pady=5)
        buttons.append(button)
    select(0)
    return pages


def header(parent, title, subtitle):
    """Нарисовать стеклянную шапку и эмблему сети в масштабе текущего окна."""
    scale = parent.winfo_fpixels("1i") / 96
    canvas = tk.Canvas(parent, height=round(86*scale), bg=NIGHT, bd=0, highlightthickness=0)
    canvas.pack(fill="x", pady=(0, 10))
    surface = _glass_surface()
    logo = ImageTk.PhotoImage(_network_logo(round(44 * scale)), master=canvas)

    def paint(event):
        w, h = event.width, event.height
        if w < 30 or h < 20:
            return
        r = round(10*scale)
        tile = surface.resize((w, h), Image.Resampling.BILINEAR).convert("RGBA")
        factor = 3
        mask = Image.new("L", (w*factor, h*factor))
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w*factor-1, h*factor-1), r*factor, fill=255)
        mask = mask.resize((w, h), Image.Resampling.LANCZOS)
        tile.putalpha(mask)
        draw = ImageDraw.Draw(tile)
        draw.rounded_rectangle((0,0,w-1,h-1), r, outline="#713924")
        canvas.surface_image = ImageTk.PhotoImage(tile, master=canvas)
        canvas.delete("all")
        canvas.create_image(0,0, image=canvas.surface_image, anchor="nw")
        canvas.create_image(42*scale, h/2, image=logo)
        canvas.logo_image = logo
        canvas.create_text(83*scale,h*.39,text=title,anchor="w",fill="#fff7ff",font=("Segoe UI",18,"bold"))
        canvas.create_text(84*scale,h*.72,text=subtitle,anchor="w",fill="#e5c8b9",font=("Segoe UI",10))

    canvas.bind("<Configure>", paint)
