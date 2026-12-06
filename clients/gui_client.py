#!/usr/bin/env python3
import base64
import hashlib
import queue
import socket
import sys
import threading
from pathlib import Path

import customtkinter as ctk
import socks
from cryptography.fernet import Fernet

if getattr(sys, 'frozen', False):
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent

ONION_FILE = APP_DIR/ 'onion.txt'
SERVER_ONION = '' #your server onion adress
PORT = 5731

def get_tor_port() -> int:
    try:
        with socket.create_connection(('127.0.0.1',9050), timeout=0.5):
            return 9050
    except OSError:
        return 9150

def make_crypto_object(room_code: str) -> Fernet:
    '''creates fernet crypto object'''
    key_32_bytes = hashlib.sha256(room_code.encode('utf-8')).digest()
    fernet_key = base64.urlsafe_b64encode(key_32_bytes)
    return Fernet(fernet_key)

MAIN_SECRET = '#saturn_key_147'
MAIN_CRYPTO = make_crypto_object(MAIN_SECRET)

current_room = None
current_crypto = MAIN_CRYPTO
pending_room_code = None

def check_and_decrypt(raw_text: str) -> str:
    '''only gets crypted message and decrypts it'''
    global current_crypto
    if not current_crypto:
        return raw_text

    lines = raw_text.split('\n')
    decrypted_lines = []

    for line in lines:
        line_clean = line.strip()
        if not line_clean:
            continue

        if ']: ' in line_clean and ' [' in line_clean:
            header, rest = line_clean.split(']: ', 1)
            cipher_text, timestamp = rest.rsplit(' [', 1)

            try:
                decrypted_bytes = current_crypto.decrypt(cipher_text.strip().encode('utf-8'))
                decrypted_text = decrypted_bytes.decode('utf-8')
                
                decrypted_lines.append(f'{header}]: {decrypted_text} [{timestamp}')
            except Exception:
                decrypted_lines.append(line_clean)
        else:
            decrypted_lines.append(line_clean)

    if decrypted_lines:
        return '\n'.join(decrypted_lines) + '\n'
    return raw_text

class SaturnGuiApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()

        ctk.set_appearance_mode('dark')
        ctk.set_default_color_theme('blue')

        self.client: socket.socket | None = None

        self.title('Saturn Chat 🪐')
        self.geometry('760x500')
        self.minsize(600, 400)

        self.event_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._poll_job: str | None = None
        self._reconnect_job: str | None = None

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
                welcome_msg = client.recv(1024).decode('utf-8').replace(' Enter [login password].\n-<', '')
                self.event_queue.put(('conn_ok', (client, welcome_msg)))
            except Exception as e:
                client.close()
                self.event_queue.put(('conn_err', str(e)))

        threading.Thread(target=connect_worker, daemon=True).start()

    def _show_auth_screen(self, welcome_msg) -> None:
        if hasattr(self, 'connection_frame') and self.connection_frame.winfo_exists():
            self.connection_frame.destroy()

        self.page_label.configure(text='Authorization')
        self.status_label.configure(text=f'Status: Connected')

        self.authorization_frame = ctk.CTkFrame(self.body_frame)
        self.authorization_frame.grid(row=0, column=0, padx=40, pady=40, sticky='ew')
        self.authorization_frame.grid_columnconfigure((0, 1), weight=1)

        label = ctk.CTkLabel(self.authorization_frame, text=welcome_msg, font=ctk.CTkFont(size=30))
        label.grid(row=0, column=0, columnspan=2, padx=14, pady=20, sticky='ew')

        self.login_entry = ctk.CTkEntry(self.authorization_frame, placeholder_text='Login', height=36, font=ctk.CTkFont(size=14))
        self.login_entry.grid(row=1, column=0, columnspan=2, padx=14, pady=(14, 4), sticky='ew')

        self.password_entry = ctk.CTkEntry(self.authorization_frame, placeholder_text='Password', height=36, font=ctk.CTkFont(size=14), show='*')
        self.password_entry.grid(row=2, column=0, columnspan=2, padx=14, pady=(4, 8), sticky='ew')

        self.auth_feedback = ctk.CTkLabel(self.authorization_frame, text='', font=ctk.CTkFont(size=20))
        self.auth_feedback.grid(row=3, column=0, columnspan=2, padx=14, pady=16, sticky='ew')

        self.login_button = ctk.CTkButton(self.authorization_frame, text='Login', command=lambda: self._send_auth('LOGIN'))
        self.login_button.grid(row=4, column=0, padx=(14, 6), pady=8, sticky='e')

        self.register_button = ctk.CTkButton(self.authorization_frame, text='Register', command=lambda: self._send_auth('REGISTER'))
        self.register_button.grid(row=4, column=1, padx=(6, 14), pady=8, sticky='w')

    def _send_auth(self, mode: str) -> None:
        user = self.login_entry.get().strip()
        password = self.password_entry.get()

        if not user or not password:
            self.auth_feedback.configure(text='Enter both username and password.')
            return

        self.auth_feedback.configure(text='Sending request...')

        def auth_worker() -> None:
            assert isinstance(self.client, socket.socket)

            try:
                payload = f'{mode} {user} {password}'
                self.client.sendall(payload.encode('utf-8'))

                buffer = ''
                while '<END_OF_HISTORY>' not in buffer:
                    chunk = self.client.recv(1024).decode('utf-8')
                    if not chunk:
                        break
                    buffer += chunk
                    if buffer.startswith('ERROR:') and '\n' in buffer:
                        break

                parts = buffer.split('\n', 1)
                auth_status = parts[0].strip()
                history_raw = parts[1] if len(parts) > 1 else ''

                self.event_queue.put(('auth_result', (auth_status, history_raw)))
            except Exception as e:
                self.event_queue.put(('auth_result', (f'ERROR: {e}', '')))

        threading.Thread(target=auth_worker, daemon=True).start()

    def _append_chat_message(self, text: str) -> None:
        message = text.strip()
        if not message:
            return
        
        self.chat_box.configure(state='normal')
        self.chat_box.insert('end', message + '\n', 'message_gap')
        self.chat_box.configure(state='disabled')
        self.chat_box.see('end')

    def _show_chat_screen(self, history_data: str) -> None:
        if hasattr(self, 'authorization_frame') and self.authorization_frame.winfo_exists():
            self.authorization_frame.destroy()

        self.page_label.configure(text='Chat')

        self.chat_frame = ctk.CTkFrame(self.body_frame, fg_color='transparent')
        self.chat_frame.grid(row=0, column=0, sticky='nsew')
        self.chat_frame.grid_columnconfigure(0, weight=1)
        self.chat_frame.grid_rowconfigure(0, weight=1)

        self.chat_box = ctk.CTkTextbox(self.chat_frame, state='disabled', wrap='word')
        self.chat_box.grid(row=0, column=0, columnspan=2, padx=4, pady=(4, 8), sticky='nsew')
        self.chat_box.tag_config('message_gap', spacing3=10)

        self.message_entry = ctk.CTkEntry(self.chat_frame, placeholder_text='You: ', height=36)
        self.message_entry.grid(row=1, column=0, padx=(4, 6), pady=4, sticky='ew')
        self.message_entry.bind('<Return>', lambda _event: self._send_chat_message())

        send_button = ctk.CTkButton(self.chat_frame, text='Send', width=90, height=36, command=self._send_chat_message)
        send_button.grid(row=1, column=1, padx=(0, 4), pady=4)

        dectypted_history = check_and_decrypt(history_data)
        for line in dectypted_history.splitlines():
            if line.strip():
                self._append_chat_message(line.strip())

        threading.Thread(target=self._recv_worker, daemon=True).start()

    def _send_chat_message(self) -> None:
        message = self.message_entry.get().strip()
        if not message: return
        self.message_entry.delete(0, 'end')

        def send_worker() -> None:
            global current_room, current_crypto, pending_room_code
            assert isinstance(self.client, socket.socket)

            if message.startswith('/room'):
                parts = message.split()
                if len(parts) >= 5 and parts[1] == 'create':
                    pending_room_code = parts[3]
                elif len(parts) >= 4 and parts[1] == 'join':
                    pending_room_code = parts[3]

            try:
                if not message.startswith('/') and current_crypto:
                    encrypted_text = current_crypto.encrypt(message.encode('utf-8'))
                    self.client.sendall(encrypted_text)
                    self.event_queue.put(('chat_message', 'You: ' + message))
                else:
                    self.client.sendall(message.encode('utf-8'))
            except Exception as e:
                self.event_queue.put(('chat_message', f'[Error sending: {e}]'))

        threading.Thread(target=send_worker, daemon=True).start()

    def _recv_worker(self) -> None:
        assert isinstance(self.client, socket.socket)
        global current_room, current_crypto, pending_room_code
        buffer = ''

        while True:
            try:
                data = self.client.recv(1024)
                if not data:
                    self.event_queue.put(('status_lost', 'Disconnected'))
                    break
                
                buffer += data.decode('utf-8', errors='replace')

                while '\n' in buffer:
                    line, buffer = buffer.split('\n', 1)
                    clean_line = line.strip()
                    if not clean_line: continue

                    if clean_line == '<CLEAR_SCREEN>':
                        self.event_queue.put(('clear_chat', ''))
                        continue
                    elif clean_line == '<LEAVE_ROOM>':
                        current_room = None
                        current_crypto = MAIN_CRYPTO
                        self.event_queue.put(('page_title', 'Chat'))
                        continue
                    elif clean_line.startswith('<JOIN_ROOM> '):
                        room_name = clean_line.split(' ', 1)[1]
                        current_room = room_name
                        if pending_room_code:
                            current_crypto = make_crypto_object(pending_room_code)
                            pending_room_code = None
                        self.event_queue.put(('page_title', f'Room {current_room}'))
                        continue

                    decrypted_message = check_and_decrypt(clean_line)
                    for line in decrypted_message.splitlines():
                        if line.strip():
                            self.event_queue.put(('chat_message', line.strip()))
            except Exception:
                break

    def _process_events(self) -> None:
        try:
            while True:
                event_type, payload = self.event_queue.get_nowait()
                if event_type == 'conn_ok':
                    if not isinstance(payload, tuple): continue
                    self._cancel_reconnect_job()
                    self.client, welcome_msg = payload
                    self.conn_label.configure(text='Connection to Saturn Chat via Tor network... Please, wait...')
                    self._show_auth_screen(welcome_msg)
                elif event_type == 'conn_err':
                    self.client = None
                    self.status_label.configure(text='Status: Retry in 15s')
                    self.conn_label.configure(text=f'Could not connect to server: {payload}')
                    self.conn_advice.configure(text='Make sure you are connected to the Tor Network!')
                    self._cancel_reconnect_job()
                    self._reconnect_job = self.after(15000, lambda address=self.server_onion: self._on_onion_ready(address, save_file=False))
                elif event_type == 'auth_result':
                    if not isinstance(payload, tuple): continue
                    auth_status = payload[0]
                    self.auth_feedback.configure(text=auth_status)

                    if 'ERROR' in auth_status:
                        continue

                    rest_of_buffer = payload[1]
                    history_data = rest_of_buffer.replace('<END_OF_HISTORY>\n', '').replace('<END_OF_HISTORY>', '')

                    self._show_chat_screen(history_data)
                elif event_type == 'chat_message':
                    self._append_chat_message(str(payload))
                elif event_type == 'status_lost':
                    self.status_label.configure(text=f'Status: {payload}')
                elif event_type == 'page_title':
                    self.page_label.configure(text=payload)
                elif event_type == 'clear_chat':
                    self.chat_box.configure(state='normal')
                    self.chat_box.delete('0.0', 'end')
                    self.chat_box.configure(state='disabled')

        except queue.Empty:
            pass

        self._poll_job = self.after(50, self._process_events)

    def _cancel_reconnect_job(self) -> None:
        if self._reconnect_job is not None:
            self.after_cancel(self._reconnect_job)
            self._reconnect_job = None

    def _on_close(self) -> None:
        self._cancel_reconnect_job()
        if self._poll_job is not None:
            self.after_cancel(self._poll_job)
            self._poll_job = None
        if self.client is not None:
            try:
                self.client.close()
            except OSError:
                pass
        self.destroy()

if __name__ == '__main__':
    app = SaturnGuiApp()
    app.mainloop()