#!/usr/bin/env python3

import json
import os
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox

from importer import Importer
from notion_utils import extract_notion_database_id, normalize_notion_id

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")

DEFAULT_CONFIG = {
    "x_bearer_token": "",
    "notion_token": "",
    "database_url": "",
    "username": "",
    "date_from": "",
    "date_to": "",
}

class App:
    def __init__(self, root):
        self.root = root
        self.root.title("x2notion")
        self.root.geometry("860x700")
        self.log_queue = queue.Queue()
        self.notion_database_id = ""

        self.vars = {key: tk.StringVar() for key in DEFAULT_CONFIG}
        self.build_ui()
        self.load_config()
        self.reset_log()
        self.poll_log_queue()

    def build_ui(self):
        outer = ttk.Frame(self.root, padding=16)
        outer.pack(fill="both", expand=True)

        title = ttk.Label(
            outer,
            text="x2notion",
            font=("SF Pro", 18, "bold")
        )
        title.pack(anchor="w", pady=(0, 12))

        subtitle = ttk.Label(
            outer,
            text="Paste your tokens once, choose a date range, then hit Run Import.",
        )
        subtitle.pack(anchor="w", pady=(0, 16))

        form = ttk.Frame(outer)
        form.pack(fill="x")

        fields = [
            ("X Bearer Token", "x_bearer_token", True),
            ("Notion Token", "notion_token", True),
            ("Notion Database URL", "database_url", False),
            ("X Username", "username", False),
            ("From (YYYY or YYYY-MM or YYYY-MM-DD)", "date_from", False),
            ("To (YYYY or YYYY-MM or YYYY-MM-DD)", "date_to", False),
        ]

        row_index = 0
        for label_text, key, secret in fields:
            ttk.Label(form, text=label_text).grid(
                row=row_index, column=0, sticky="w", padx=(0, 12), pady=7
            )
            entry = ttk.Entry(
                form,
                textvariable=self.vars[key],
                show="*" if secret else "",
                width=72,
            )
            entry.grid(row=row_index, column=1, sticky="ew", pady=7)

            row_index += 1

        form.columnconfigure(1, weight=1)

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=(18, 12))

        self.run_button = ttk.Button(
            buttons,
            text="Run Import",
            command=self.start_run
        )
        self.run_button.pack(side="left")

        ttk.Label(outer, text="Console Log").pack(anchor="w")

        log_frame = ttk.Frame(outer)
        log_frame.pack(fill="both", expand=True, pady=(6, 0))

        self.log_text = tk.Text(log_frame, height=22, wrap="word")
        self.log_text.pack(side="left", fill="both", expand=True)

        scrollbar = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        scrollbar.pack(side="right", fill="y")
        self.log_text.configure(yscrollcommand=scrollbar.set)

    def load_config(self):
        data = DEFAULT_CONFIG.copy()
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    loaded = json.load(f)

                old_database_id = str(loaded.get("database_id", "")).strip()
                if old_database_id and not str(loaded.get("database_url", "")).strip():
                    migrated_id = normalize_notion_id(old_database_id)
                    if migrated_id:
                        loaded["database_url"] = f"https://www.notion.so/{migrated_id}"
                        self.log("Migrated saved Notion Database ID to Notion Database URL.")
                    else:
                        self.log("Saved Notion Database ID is invalid. Please paste a Notion Database URL.")

                for key in DEFAULT_CONFIG:
                    if key in loaded:
                        data[key] = loaded[key]
            except Exception as e:
                self.log(f"Could not load config: {e}")

        for key in DEFAULT_CONFIG:
            value = data.get(key, "")
            self.vars[key].set(str(value))

    def save_config(self):
        data = {key: var.get().strip() for key, var in self.vars.items()}
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def log(self, message):
        self.log_queue.put(message)

    def poll_log_queue(self):
        try:
            while True:
                message = self.log_queue.get_nowait()
                self.log_text.insert("end", message + "\n")
                self.log_text.see("end")
        except queue.Empty:
            pass
        self.root.after(100, self.poll_log_queue)

    def reset_log(self):
        try:
            while True:
                self.log_queue.get_nowait()
        except queue.Empty:
            pass
        self.log_text.delete("1.0", "end")

    def validate(self):
        database_url = self.vars["database_url"].get().strip()
        required = [
            ("X Bearer Token", self.vars["x_bearer_token"].get().strip()),
            ("Notion Token", self.vars["notion_token"].get().strip()),
            ("Notion Database URL", database_url),
            ("X Username", self.vars["username"].get().strip()),
        ]
        missing = [label for label, value in required if not value]
        if missing:
            raise ValueError("Missing required fields: " + ", ".join(missing))

        try:
            self.notion_database_id = extract_notion_database_id(database_url)
        except ValueError as e:
            raise ValueError(str(e))

    def set_running(self, running):
        state = "disabled" if running else "normal"
        self.run_button.config(state=state)

    def start_run(self):
        try:
            self.validate()
            self.save_config()
        except Exception as e:
            messagebox.showerror("Validation Error", str(e))
            return

        self.set_running(True)
        self.log("Starting import...")

        thread = threading.Thread(target=self.run_import, daemon=True)
        thread.start()

    def run_import(self):
        try:
            importer = Importer(
                notion_token=self.vars["notion_token"].get().strip(),
                x_bearer_token=self.vars["x_bearer_token"].get().strip(),
                database_id=self.notion_database_id,
                username=self.vars["username"].get().strip(),
                log_func=self.log,
            )

            result = importer.run(
                date_from=self.vars["date_from"].get().strip(),
                date_to=self.vars["date_to"].get().strip(),
            )

            self.log(f"Import finished for user ID {result['user_id']}.")
        except Exception as e:
            self.log(f"ERROR: {e}")
            self.root.after(0, lambda: messagebox.showerror("Import Error", str(e)))
        finally:
            self.root.after(0, lambda: self.set_running(False))


def main():
    root = tk.Tk()
    try:
        from tkinter import font
        default_font = font.nametofont("TkDefaultFont")
        default_font.configure(size=12)
    except Exception:
        pass

    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
