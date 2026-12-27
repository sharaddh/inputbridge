from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Callable


class Card(tk.Frame):
    def __init__(self, master: Any, theme: Any, padding: tuple[int, int] | None = None, **kwargs: Any) -> None:
        super().__init__(
            master,
            bd=0,
            highlightthickness=1,
            bg=theme.palette.surface,
            highlightbackground=theme.palette.border,
            **kwargs,
        )
        self.body = ttk.Frame(self, style="Card.TFrame", padding=padding or (theme.spacing["card_pad"], theme.spacing["md"]))
        self.body.pack(fill=tk.BOTH, expand=True)
        self._theme = theme
        theme.subscribe(self._on_palette)

    def _on_palette(self, palette: Any) -> None:
        self.configure(bg=palette.surface, highlightbackground=palette.border)


class ScrolledFrame(ttk.Frame):
    def __init__(self, master: Any, theme: Any, **kwargs: Any) -> None:
        super().__init__(master, **kwargs)
        self.theme = theme
        self.canvas = tk.Canvas(self, bd=0, highlightthickness=0, bg=theme.palette.bg)
        self.scrollbar = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas, style="TFrame")
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self._scrolled)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        top = self.winfo_toplevel()
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            top.bind(event, self._on_mousewheel, add="+")
        theme.subscribe(self._on_palette)

    def _on_palette(self, palette: Any) -> None:
        self.canvas.configure(bg=palette.bg)

    def _scrolled(self, first: str, last: str) -> None:
        if float(first) <= 0 and float(last) >= 1:
            self.scrollbar.pack_forget()
        else:
            if not self.scrollbar.winfo_manager():
                self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y, before=self.canvas)
            self.scrollbar.set(first, last)

    def _on_inner_configure(self, event: Any) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event: Any) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def _on_mousewheel(self, event: Any) -> None:
        if not self.winfo_ismapped() or self.canvas.yview() == (0.0, 1.0):
            return
        target = self.winfo_containing(event.x_root, event.y_root)
        while target is not None and target is not self:
            if isinstance(target, (tk.Text, ttk.Combobox)):
                return
            target = target.master
        if target is None:
            return
        if event.delta:
            self.canvas.yview_scroll(int(-event.delta / 120) or (-1 if event.delta > 0 else 1), "units")
        elif event.num == 4:
            self.canvas.yview_scroll(-1, "units")
        elif event.num == 5:
            self.canvas.yview_scroll(1, "units")


def wrap_on_resize(widget: Any, master: Any, inset: int = 8) -> None:
    def on_configure(event: Any) -> None:
        width = max(140, event.width - inset)
        try:
            widget.configure(wraplength=width)
            return
        except tk.TclError:
            pass
        for child in widget.winfo_children():
            try:
                child.configure(wraplength=width)
            except tk.TclError:
                pass

    master.bind("<Configure>", on_configure, add="+")
