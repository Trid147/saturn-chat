#!/usr/bin/env python3
import queue
import socket
import socks
import threading
import time
import customtkinter as ctk
from pathlib import Path

ONION_FILE = Path(__file__).resolve().parent / 'onion.txt'
SERVER_ONION = '' #your server onion adress
PORT = 5731

def get_tor_port() -> int:
    try:
        with socket.create_connection(('127.0.0.1',9050), timeout=0.5):
            return 9050
    except OSError:
        return 9150

class SaturnGuiApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()

        ctk.set_appearance_mode('dark')
        ctk.set_default_color_theme('blue')

        self.title('Saturn Chat')
        self.geometry('760x500')
        self.minsize(600, 400)

        self.event_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._poll_job: str | None = None

        self._build_ui()
        self.protocol('WM_DELETE_WINDOW', self._on_close)

        self._poll_job = self.after(50, self._process_events)
    
    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        top_bar = ctk.CTkFrame(self)
        top_bar.grid(row=0, column=0, padx=12, pady=(12, 6), sticky='ew')
        top_bar.grid_columnconfigure(0, weight=1, uniform='side')
        top_bar.grid_columnconfigure(1, weight=0)
        top_bar.grid_columnconfigure(2, weight=1, uniform='side')

        self.page_label = ctk.CTkLabel(top_bar, text='Determining the server address', font=ctk.CTkFont(size=20))
        self.page_label.grid(row=0, column=1, padx=(8, 12), pady=10, sticky='ew')

        self.status_label = ctk.CTkLabel(top_bar, text='Status: Not connected', anchor='e',)
        self.status_label.grid(row=0, column=2, padx=(8, 12), pady=10, sticky='ew')

        self.body_frame = ctk.CTkFrame(self, fg_color='transparent')
        self.body_frame.grid(row=1, column=0, padx=12, pady=(6, 12), sticky='nsew')
        self.body_frame.grid_columnconfigure(0, weight=1)
        self.body_frame.grid_rowconfigure(0, weight=1)

        self._check_initial_onion()

    def _check_initial_onion(self) -> None:
        if SERVER_ONION.strip():
            self._on_onion_ready(SERVER_ONION.strip(), save_file=False)
            return

        if ONION_FILE.exists():
            saved = ONION_FILE.read_text(encoding='utf-8').strip()
            if saved:
                self._on_onion_ready(saved, save_file=False)
                return

        self._show_onion_prompt()

    def _show_onion_prompt(self) -> None:
        self.address_frame = ctk.CTkFrame(self.body_frame)
        self.address_frame.grid(row=0, column=0, padx=40, pady=40, sticky='ew')
        self.address_frame.grid_columnconfigure(0, weight=1)

        label = ctk.CTkLabel(self.address_frame, text='No server address attached. Paste your server .onion address:', anchor='w',)
        label.grid(row=0, column=0, columnspan=2, padx=14, pady=(14, 8), sticky='ew')

        self.onion_entry = ctk.CTkEntry(self.address_frame, placeholder_text='example.onion')
        self.onion_entry.grid(row=1, column=0, padx=(14, 8), pady=(0, 14), sticky='ew')

        save_btn = ctk.CTkButton(self.address_frame, text='Save', width=90, command=self._submit_onion)
        save_btn.grid(row=1, column=1, padx=(0, 14), pady=(0, 14))

    def _submit_onion(self) -> None:
        address = self.onion_entry.get().strip()
        if not address:
            self.status_label.configure(text='Status: Not connected')
            return
        self._on_onion_ready(address, save_file=True)

    def _on_onion_ready(self, address: str, save_file: bool) -> None:
        if save_file:
            ONION_FILE.write_text(address + '\n', encoding='utf-8')

        if hasattr(self, 'address_frame') and self.address_frame.winfo_exists():
            self.address_frame.destroy()

        self.server_onion = address
        self.page_label.configure(text='Connection page')
        self.status_label.configure(text=f'Status: Connecting ({address[:12]}...)')

        tor_port = get_tor_port()
        socks.set_default_proxy(socks.SOCKS5, '127.0.0.1', tor_port)
        socket.socket = socks.socksocket
        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

        self.connection_frame = ctk.CTkFrame(self.body_frame)
        self.connection_frame.grid(row=0, column=0, padx=40, pady=40, sticky='ew')
        self.connection_frame.grid_columnconfigure(0, weight=1)

        self.conn_label = ctk.CTkLabel(self.connection_frame, text='', anchor='w',)
        self.conn_label.grid(row=0, column=0, columnspan=2, padx=14, pady=(14, 4), sticky='ew')

        self.conn_advice = ctk.CTkLabel(self.connection_frame, text='', anchor='w',)
        self.conn_advice.grid(row=1, column=0, columnspan=2, padx=14, pady=(4, 8), sticky='ew')

        def connect_worker() -> None:
            try:
                client.connect((address,PORT))
                self.event_queue.put(('conn_ok', client))
            except Exception as e:
                client.close()
                self.event_queue.put(('conn_err', str(e)))
                self.conn_label.configure(text=f'Could not connect to server: {e}')
                self.conn_advice.configure(text='Make sure you are connected to the Tor Network!')

        threading.Thread(target=connect_worker, daemon=True).start()

    def _process_events(self) -> None:
        try:
            while True:
                event_type, payload = self.event_queue.get_nowait()
                if event_type == 'conn_ok':
                    self.client = payload
                    self.conn_label.configure(text='Connection to Saturn Chat via Tor network... Please, wait...')
                elif event_type == 'conn_err':
                    self.conn_label.configure(text=f'Could not connect to server: {payload}')
                    self.conn_advice.configure(text='Make sure you are connected to the Tor Network!')
        except queue.Empty:
            pass

        self._poll_job = self.after(50, self._process_events)

    def _on_close(self) -> None:
        if self._poll_job is not None:
            self.after_cancel(self._poll_job)
            self._poll_job = None
        self.destroy()

if __name__ == '__main__':
    app = SaturnGuiApp()
    app.mainloop()