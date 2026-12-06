#!/usr/bin/env python3
import base64
import hashlib
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

import socks
from cryptography.fernet import Fernet

if getattr(sys, 'frozen', False):
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent

ONION_FILE = APP_DIR/ 'onion.txt'
SERVER_ONION = '' #your server onion adress
PORT = 5731

def resolve_server_onion(hardcoded_onion: str = '') -> str:
    if hardcoded_onion.strip():
        return hardcoded_onion.strip()

    if ONION_FILE.exists():
        address = ONION_FILE.read_text(encoding='utf-8').strip()
        if address:
            return address

    address = ''
    while not address:
        address = input('No server address attached.\nPaste your server address: ').strip()
    ONION_FILE.write_text(address + '\n', encoding='utf-8')
    return address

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

def receive_messages(client_socket):
    '''thread which only accepts messages from the server'''
    global current_room, current_crypto, pending_room_code
    buffer = ''

    while True:
        try:
            data = client_socket.recv(1024)
            if not data:
                print('\nDisconnected from the server.')
                break

            buffer += data.decode('utf-8', errors='replace')

            while '\n' in buffer:
                line, buffer = buffer.split('\n', 1)
                clean_line = line.strip()
                if not clean_line: continue

                if clean_line == '<CLEAR_SCREEN>':
                    subprocess.run(['cls' if os.name == 'nt' else 'clear'], check=False)
                    sys.stdout.write('You: ')
                    sys.stdout.flush()
                    continue
                elif clean_line == '<LEAVE_ROOM>':
                    current_room = None
                    current_crypto = MAIN_CRYPTO
                    continue
                elif clean_line.startswith('<JOIN_ROOM> '):
                    room_name = clean_line.split(' ', 1)[1]
                    current_room = room_name
                    if pending_room_code:
                        current_crypto = make_crypto_object(pending_room_code)
                        pending_room_code = None
                    continue

                decrypted_message = check_and_decrypt(clean_line)
                sys.stdout.write(f'\r\033[K{decrypted_message}You: ')
                sys.stdout.flush()
        except Exception:
            break

def main():
    global current_room, current_crypto, pending_room_code

    tor_port = get_tor_port()

    socks.set_default_proxy(socks.SOCKS5, '127.0.0.1', tor_port)

    server = resolve_server_onion(SERVER_ONION)

    socket.socket = socks.socksocket

    client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

    try:
        print('Connection to Saturn Chat via Tor network... Please, wait...')
        client.connect((server,PORT))
    except Exception as e:
        print(f'Could not connect to server: {e}')
        print('Make sure you are connect to the Tor Network!')
        return

    welcome_msg = client.recv(1024).decode('utf-8')
    try:
        mode = int(input('Choose what to do first:\n1. Login\n2. Register\n-< '))
        if mode == 1:
            mode = 'LOGIN'
        elif mode == 2:
            mode = 'REGISTER'
        else:
            print('Incorrect option!')
            return
    except ValueError:
        print('Incorrect option!')
        return
    while True:
        auth_input = input(welcome_msg)
        finished_form = f'{mode} {auth_input}'
        client.sendall(finished_form.encode('utf-8'))

        buffer = ''
        while '<END_OF_HISTORY>' not in buffer:
            chunk = client.recv(1024).decode('utf-8')
            if not chunk:
                break
            buffer += chunk
            if buffer.startswith('ERROR:') and '\n' in buffer:
                break

        parts = buffer.split('\n', 1)
        auth_status = parts[0]
        print(auth_status)

        if 'ERROR' not in auth_status:
            break

    rest_of_buffer = parts[1] if len(parts) > 1 else ''

    history_data = rest_of_buffer.replace('<END_OF_HISTORY>\n', '').replace('<END_OF_HISTORY>', '')

    if history_data.strip():
        sys.stdout.write(check_and_decrypt(history_data))
        sys.stdout.flush()
        
    receive_thread = threading.Thread(target=receive_messages, args=(client,), daemon=True)
    receive_thread.start()

    try:
        while True:
            message = input('You: ')
            if not message.strip():
                continue

            if message.startswith('/room'):
                parts = message.split()
                if len(parts) >= 5 and parts[1] == 'create':
                    pending_room_code = parts[3]
                elif len(parts) >= 4 and parts[1] == 'join':
                    pending_room_code = parts[3]

            if not message.startswith('/') and current_crypto:
                encrypted_text = current_crypto.encrypt(message.encode('utf-8'))
                client.sendall(encrypted_text)
            else:
                client.sendall(message.encode('utf-8'))
    finally:
        client.close()
        print('Disconnected.')

if __name__ == '__main__':
    main()