from __future__ import annotations

import json
import tkinter as tk
from dataclasses import asdict, dataclass

import mss
from PIL import Image, ImageTk

from .utils import enable_dpi_awareness


@dataclass(slots=True)
class PickedRegion:
    left: int
    top: int
    width: int
    height: int


def pick_region(name: str = "region", copy_to_clipboard: bool = True) -> PickedRegion | None:
    enable_dpi_awareness()

    with mss.mss() as sct:
        monitor = sct.monitors[0]
        shot = sct.grab(monitor)

    image = Image.frombytes("RGB", shot.size, shot.rgb)
    origin_left = int(monitor["left"])
    origin_top = int(monitor["top"])

    root = tk.Tk()
    root.title(f"Pick {name}")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{image.width}x{image.height}{origin_left:+d}{origin_top:+d}")

    canvas = tk.Canvas(root, width=image.width, height=image.height, highlightthickness=0)
    canvas.pack(fill="both", expand=True)

    background = ImageTk.PhotoImage(image)
    canvas.create_image(0, 0, anchor="nw", image=background)
    canvas.create_rectangle(
        0,
        0,
        image.width,
        36,
        fill="#111111",
        outline="",
        stipple="gray50",
    )
    canvas.create_text(
        14,
        18,
        anchor="w",
        fill="white",
        text="拖拽选择区域，松开鼠标完成，Esc 取消",
        font=("Microsoft YaHei UI", 12),
    )

    state: dict[str, int | None | PickedRegion] = {
        "start_x": None,
        "start_y": None,
        "rect_id": None,
        "region": None,
    }

    def on_press(event: tk.Event[tk.Misc]) -> None:
        state["start_x"] = int(event.x)
        state["start_y"] = int(event.y)
        if state["rect_id"]:
            canvas.delete(state["rect_id"])
        state["rect_id"] = canvas.create_rectangle(
            event.x,
            event.y,
            event.x,
            event.y,
            outline="#00ff7f",
            width=2,
        )

    def on_drag(event: tk.Event[tk.Misc]) -> None:
        rect_id = state["rect_id"]
        if not rect_id:
            return
        canvas.coords(
            rect_id,
            state["start_x"],
            state["start_y"],
            event.x,
            event.y,
        )

    def on_release(event: tk.Event[tk.Misc]) -> None:
        start_x = int(state["start_x"] or 0)
        start_y = int(state["start_y"] or 0)
        end_x = int(event.x)
        end_y = int(event.y)

        left = min(start_x, end_x) + origin_left
        top = min(start_y, end_y) + origin_top
        width = abs(end_x - start_x)
        height = abs(end_y - start_y)

        if width < 5 or height < 5:
            return

        state["region"] = PickedRegion(
            left=left,
            top=top,
            width=width,
            height=height,
        )
        root.destroy()

    def on_escape(_: tk.Event[tk.Misc]) -> None:
        root.destroy()

    canvas.bind("<ButtonPress-1>", on_press)
    canvas.bind("<B1-Motion>", on_drag)
    canvas.bind("<ButtonRelease-1>", on_release)
    root.bind("<Escape>", on_escape)
    root.mainloop()

    region = state["region"]
    if isinstance(region, PickedRegion):
        payload = json.dumps(asdict(region), ensure_ascii=False, indent=2)
        print(payload)
        if copy_to_clipboard:
            try:
                import pyperclip

                pyperclip.copy(payload)
                print("坐标已复制到剪贴板。")
            except Exception:
                pass
        return region

    print("已取消区域选择。")
    return None
