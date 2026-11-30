"""The Windows folder picker, shown on top of the browser window."""
import threading

_lock = threading.Lock()


def pick_folder(title, start=""):
    with _lock:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        root.update()
        try:
            path = filedialog.askdirectory(parent=root, title=title, initialdir=start or None, mustexist=True)
        finally:
            root.destroy()
        return (path or "").replace("/", "\\")


def pick_zip(start=""):
    with _lock:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        root.update()
        try:
            path = filedialog.askopenfilename(parent=root, title="Choose a zip file", initialdir=start or None,
                                              filetypes=[("Zip archives", "*.zip")])
        finally:
            root.destroy()
        return (path or "").replace("/", "\\")
