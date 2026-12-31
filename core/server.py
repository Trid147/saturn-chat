import json
import socket
import threading
import time
from datetime import datetime
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

HOST = ''
PORT = 5731

ph = PasswordHasher()

# file system
server_dir = Path(__file__).parent
data_dir = server_dir / 'data'
data_dir.mkdir(exist_ok=True)

room_histories_dir = data_dir / 'room_histories'
database = data_dir / 'database.json'
messages_history = data_dir / 'messages_history.jsonl'
rooms = data_dir / 'rooms.json'
room_histories_dir.mkdir(exist_ok=True)

clients = []
client_locks = threading.Lock()

users = {}
user_locks = threading.Lock()

active_users = {}
active_users_locks = threading.Lock()

active_rooms = {}
room_locks = threading.Lock()

user_locations = {}
user_location_locks = threading.Lock()

if not database.exists():
    with open(database, 'w', encoding='utf-8') as file:
        json.dump({}, file)

if not messages_history.exists():
    messages_history.touch()

if not rooms.exists():
    with open(rooms, 'w', encoding='utf-8') as file:
        json.dump({}, file)

with open(database, 'r', encoding='utf-8') as file:
    users = json.load(file)

with open(rooms, 'r', encoding='utf-8') as file:
    active_rooms = json.load(file)

history_lock = threading.Lock()

start_time = 0

def process_command(client, username, command, args):
    if command == '/w':
        error_message = 'Wrong format. Usage: "/w [username] [message]"\n'
        if len(args) >= 2:
            target_user = args[0]
            private_message = ' '.join(args[1:])
            if active_users.get(target_user):
                target_socket = active_users.get(target_user)
                formatted_message = f'PM from {username}: {private_message}\n'
                target_socket.sendall(formatted_message.encode('utf-8')) #type: ignore
            else:
                client.sendall(error_message.encode('utf-8'))
        else:
            client.sendall(error_message.encode('utf-8'))
    elif command == '/password':
        error_message = 'Wrong format. Usage: "/password [old_password] [new_password]"\n'
        if len(args) == 2:
            old_password = args[0]
            new_password = args[1]

            if verify_password(users[username], old_password):
                with user_locks:
                    users[username] = hash_password(new_password)
                    with open(database, 'w', encoding='utf-8') as file:
                        json.dump(users, file, ensure_ascii=False, indent=4)
                client.sendall('Password changed successfully.\n'.encode('utf-8'))
            else:
                client.sendall('Wrong old password.\n'.encode('utf-8'))
        else:
            client.sendall(error_message.encode('utf-8'))
    elif command == '/uptime':
        global start_time
        running_time = int(time.time() - start_time)
        client.sendall(f'Server running for {running_time} seconds.\n'.encode('utf-8'))
    elif command == '/ping':
        client.sendall(f'Pong!\n'.encode('utf-8'))
    elif command == '/online':
        online_list = ['Users online:\n']
        for user in active_users:
            online_list.append(f'{user}\n')
        online_string = ''.join(online_list)
        client.sendall(online_string.encode('utf-8'))
    elif command == '/clear':
        client.sendall('<CLEAR_SCREEN>\n'.encode('utf-8'))
    elif command == '/room':
        error_message = 'Wrong format. Usage: "/room create/delete/join/leave/setpass [room_name]"\n'
        if args:
            subcommand = args[0]
            with room_locks:
                if subcommand == 'create':
                    error_message = 'Wrong format. Usage: "/room create [name] [code] [password]"\n'
                    room_name = args[1] if len(args) > 1 else None
                    room_code = args[2] if len(args) > 2 else None
                    room_password = args[3] if len(args) > 3 else None
                    if not room_name or not room_code or not room_password:
                        client.sendall(error_message.encode('utf-8'))
                        return
                    
                    if room_name not in active_rooms:
                        active_rooms[room_name] = {'code': hash_password(room_code), 'password': hash_password(room_password), 'members': [username], 'banned': []}
                        with open(rooms, 'w', encoding='utf-8') as file:
                            json.dump(active_rooms, file, ensure_ascii=False, indent=4)
                        with user_location_locks:
                            user_locations[username] = room_name
                        client.sendall(f'<CLEAR_SCREEN>\n'.encode('utf-8'))
                        client.sendall(f'<JOIN_ROOM> {room_name}\n'.encode('utf-8'))
                        client.sendall(f'Room {room_name} successfully created.\n'.encode('utf-8'))
                    else:
                        client.sendall(f'Room {room_name} already exists!\n'.encode('utf-8'))
                elif subcommand == 'delete':
                    room_name = args[1] if len(args) > 1 else None
                    room_password = args[2] if len(args) > 2 else None
                    error_message = 'Wrong format. Usage: "/room delete [name] [password]"\n'
                    if not room_name or not room_password:
                        client.sendall(error_message.encode('utf-8'))
                        return

                    room = active_rooms.get(room_name)
                    if room:
                        for member in active_rooms[room_name]['members']:
                            if member == username:
                                client.sendall('You can not delete a room in which you are.\n'.encode('utf-8'))
                                return
                    
                        if verify_password(room['password'], room_password):
                            del active_rooms[room_name]
                            with open(rooms, 'w', encoding='utf-8') as file:
                                json.dump(active_rooms, file, ensure_ascii=False, indent=4)
                            with user_location_locks:
                                for user, location in list(user_locations.items()):
                                    if location == room_name:
                                        del user_locations[user]
                            with history_lock:
                                history_file = room_histories_dir / f'room_history_{room_name}.jsonl'
                                if history_file.exists():
                                    history_file.unlink()
                            client.sendall(f'Room {room_name} successfully deleted.\n'.encode('utf-8'))
                        else:
                            client.sendall('Wrong room password.\n'.encode('utf-8')) 
                    else:
                        client.sendall(f'Room with name: {room_name} not found.\n'.encode('utf-8'))
                elif subcommand == 'join':
                    room_name = args[1] if len(args) > 1 else None
                    room_code = args[2] if len(args) > 2 else None
                    error_message = 'Wrong format. Usage: "/room join [name] [code]"\n'
                    if not room_name or not room_code:
                        client.sendall(error_message.encode('utf-8'))
                        return
                    
                    room = active_rooms.get(room_name)
                    if room:
                        if verify_password(room['code'], room_code):
                            if not username in room['banned']:
                                active_rooms[room_name]['members'].append(username)
                                with open(rooms, 'w', encoding='utf-8') as file:
                                    json.dump(active_rooms, file, ensure_ascii=False, indent=4)
                                with user_location_locks:
                                    user_locations[username] = room_name
                                client.sendall(f'<CLEAR_SCREEN>\n'.encode('utf-8'))
                                client.sendall(f'<JOIN_ROOM> {room_name}\n'.encode('utf-8'))
                                client.sendall(f'You successfully joined {room_name} room.\n'.encode('utf-8'))

                                history_file = room_histories_dir / f'room_history_{room_name}.jsonl'
                                if history_file.exists():
                                    with history_lock:
                                        with open(history_file, 'r', encoding='utf-8') as hist_file:
                                            for line in hist_file:
                                                if line.strip():
                                                    try:
                                                        original_message = json.loads(line.strip())
                                                        client.sendall(f"{original_message}\n".encode('utf-8'))
                                                    except Exception:
                                                        client.sendall(f"{line.strip()}\n".encode('utf-8'))
                            else:
                                client.sendall(f'Sorry, you are banned in this room.\n'.encode('utf-8'))
                        else:
                            client.sendall('Wrong room code.\n'.encode('utf-8')) 
                    else:
                        client.sendall(f'Room with name: {room_name} not found.\n'.encode('utf-8'))
                elif subcommand == 'leave':
                    room_name = args[1] if len(args) > 1 else None
                    error_message = 'Wrong format. Usage: "/room leave [name]"\n'
                    if not room_name:
                        client.sendall(error_message.encode('utf-8'))
                        return
                    
                    room = active_rooms.get(room_name)
                    if room:
                        for user in active_rooms[room_name]['members']:
                            if user == username:
                                active_rooms[room_name]['members'].remove(user)
                                with open(rooms, 'w', encoding='utf-8') as file:
                                    json.dump(active_rooms, file, ensure_ascii=False, indent=4)
                                with user_location_locks:
                                    if username in user_locations:
                                        del user_locations[username]
                                client.sendall(f'<CLEAR_SCREEN>\n'.encode('utf-8'))
                                client.sendall(f'<LEAVE_ROOM>\n'.encode('utf-8'))

                                with history_lock:
                                    with open(messages_history, 'r', encoding='utf-8') as file:
                                        clean_lines = [line.strip().replace('"', '') for line in file if line.strip()]

                                if clean_lines:
                                    for line in clean_lines:
                                        client.sendall(f'{line}\n'.encode('utf-8'))

                                client.sendall(f'You successfully left {room_name} room.\n'.encode('utf-8'))
                    else:
                        client.sendall(f'Room with name: {room_name} not found.\n'.encode('utf-8'))
                elif subcommand == 'setpass':
                    room_name = args[1] if len(args) > 1 else None
                    room_password = args[2] if len(args) > 2 else None
                    new_password = args[3] if len(args) > 3 else None
                    error_message = 'Wrong format. Usage: "/room setpass [name] [old_password] [new_password]"\n'
                    if not room_name or not room_password or not new_password:
                        client.sendall(error_message.encode('utf-8'))
                        return

                    room = active_rooms.get(room_name)
                    if room:
                        if verify_password(room['password'], room_password):
                            active_rooms[room_name]['password'] = hash_password(new_password)
                            
                            with open(rooms, 'w', encoding='utf-8') as file:
                                json.dump(active_rooms, file, ensure_ascii=False, indent=4)
                                
                            client.sendall('You successfully changed room password.\n'.encode('utf-8'))
                        else:
                            client.sendall('Wrong room password.\n'.encode('utf-8')) 
                    else:
                        client.sendall(f'Room with name: {room_name} not found.\n'.encode('utf-8'))
                else:
                    client.sendall(error_message.encode('utf-8'))
        else:
            client.sendall(error_message.encode('utf-8'))
    elif command == '/kick':
        error_message = 'Wrong format. Usage: /kick [username] [room_name] [room_password]\n'
        if len(args) == 3:
            user = args[0]
            room_name = args[1]
            room_password = args[2]

            with room_locks:
                room = active_rooms.get(room_name)
                if room:
                    if verify_password(room['password'], room_password):
                        member_found = False
                        for member in active_rooms[room_name]['members']:
                            if member == user:
                                member_found = True
                                active_rooms[room_name]['members'].remove(user)

                                with open(rooms, 'w', encoding='utf-8') as file:
                                    json.dump(active_rooms, file, ensure_ascii=False, indent=4)

                                with user_location_locks:
                                    if user in user_locations:
                                        del user_locations[user]

                                client.sendall(f'User {user} kicked from room {room_name}.\n'.encode('utf-8'))
                                target_socket = active_users.get(user)
                                
                                if target_socket:
                                    payload = (
                                        '<CLEAR_SCREEN>\n'
                                        '<LEAVE_ROOM>\n'
                                        f'You have been kicked from room {room_name}\n'
                                    )
                                    target_socket.sendall(payload.encode('utf-8'))

                        if not member_found:
                            client.sendall(f'User {user} is not in room.\n'.encode('utf-8'))
                    else:
                        client.sendall('Wrong room password.\n'.encode('utf-8'))
                else:
                    client.sendall(f'Room {room_name} not found.\n'.encode('utf-8'))
        else:
            client.sendall(error_message.encode('utf-8'))
    elif command == '/ban':
        error_message = 'Wrong format. Usage: /ban [username] [room_name] [room_password]\n'
        if len(args) == 3:
            user = args[0]
            room_name = args[1]
            room_password = args[2]

            with room_locks:
                room = active_rooms.get(room_name)
                if room:
                    if verify_password(room['password'], room_password):
                        active_rooms[room_name]['banned'].append(user)

                        member_found = False
                        for member in active_rooms[room_name]['members']:
                            if member == user:
                                member_found = True
                                active_rooms[room_name]['members'].remove(user)

                                with user_location_locks:
                                    if user in user_locations:
                                        del user_locations[user]

                                target_socket = active_users.get(user)
                                if target_socket:
                                    payload = (
                                        '<CLEAR_SCREEN>\n'
                                        '<LEAVE_ROOM>\n'
                                        f'You have been banned in room {room_name}\n'
                                    )
                                    target_socket.sendall(payload.encode('utf-8'))

                        with open(rooms, 'w', encoding='utf-8') as file:
                            json.dump(active_rooms, file, ensure_ascii=False, indent=4)
                        client.sendall(f'User {user} banned in room {room_name}.\n'.encode('utf-8'))
                    else:
                        client.sendall('Wrong room password.\n'.encode('utf-8'))
                else:
                    client.sendall(f'Room {room_name} not found.\n'.encode('utf-8'))
        else:
            client.sendall(error_message.encode('utf-8'))
    elif command == '/unban':
        error_message = 'Wrong format. Usage: /unban [username] [room_name] [room_password]\n'
        if len(args) == 3:
            user = args[0]
            room_name = args[1]
            room_password = args[2]

            with room_locks:
                room = active_rooms.get(room_name)
                if room:
                    if verify_password(room['password'], room_password):
                        if user in active_rooms[room_name]['banned']:
                            active_rooms[room_name]['banned'].remove(user)
                            with open(rooms, "w", encoding="utf-8") as file:
                                json.dump(active_rooms, file, ensure_ascii=False, indent=4)
                            client.sendall(f'User {user} unbanned in room {room_name}\n'.encode('utf-8'))
                        else:
                            client.sendall(f'User {user} is not banned in room {room_name}.\n'.encode('utf-8'))
                    else:
                        client.sendall('Wrong room password.\n'.encode('utf-8'))
                else:
                    client.sendall(f'Room {room_name} not found.\n'.encode('utf-8'))
        else:
            client.sendall(error_message.encode('utf-8'))
    elif command == '/here':
        room = None
        for active_room in active_rooms.values():
            if username in active_room['members']:
                room = active_room
                break
        
        if room:
            online_list = ['Room users online:\n']
            for user in room['members']:
                online_list.append(f'{user}\n')
            online_string = ''.join(online_list)
            client.sendall(online_string.encode('utf-8'))
        else:
            client.sendall('You are not in any room.'.encode('utf-8'))
    elif command == '/help':
        help_info = [
            '/w - send private message to user',
            '/password - change account password',
            '/uptime - check server work time',
            '/ping - standard command to check connection',
            '/online - show list of online users',
            '/clear - clear output',
            '/room - handle rooms',
            '/help - show list of all commands',
            '/kick - kick user from room',
            '/ban - ban user in room',
            '/unban - unban user in room',
            '/here - list of all members in room'
        ]
        message = '\n'.join(help_info)
        client.sendall(message.encode('utf-8'))
    else:
        client.sendall(f'"{command}" is not a valid command.\n'.encode('utf-8'))


def hash_password(password):
    '''hashing password for total security of database'''
    return ph.hash(password)

def verify_password(stored_hash: str, password: str) -> bool:
    '''verify a hash and a password'''
    try:
        return ph.verify(stored_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False

def broadcast(message, sender_socket, room_name):
    '''function sends the message everyone besides the sender'''
    with client_locks:
        for client in clients:
            if client != sender_socket:
                try:
                    target_user = next((u for u, s in active_users.items() if s == client), None)
                    if not message.endswith('\n'):
                        message += '\n'

                    if not room_name:
                        if user_locations.get(target_user) is None:
                            client.sendall(message.encode('utf-8'))
                    else:
                        room = active_rooms.get(room_name)
                        if room and target_user in room['members']:
                            client.sendall(message.encode('utf-8'))
                except:
                    pass

def handle_client(client_socket, client_address):
    print(f'New thread started for: {client_address}')
    username = None

    try:
        client_socket.sendall(f'\nWelcome to Saturn Chat! Enter [login password].\n-< '.encode('utf-8'))

        attempts = 0
        max_attempts = 5

        while True:
            auth_data = client_socket.recv(1024).decode('utf-8').strip()
            if not auth_data:
                return

            attempts += 1
            if attempts > max_attempts:
                client_socket.sendall('ERROR: Too many attempts. Disconnecting...\n'.encode('utf-8'))
                return

            parts = auth_data.split(maxsplit=2)
            if len(parts) != 3:
                client_socket.sendall('ERROR: Invalid format. Disconnecting...\n'.encode('utf-8'))
                continue

            mode = parts[0]
            user = parts[1]
            password = parts[2]

            # authorization checks
            auth_ok = False
            with user_locks:
                if mode == 'LOGIN':
                    if user not in users or not verify_password(users[user], password):
                        client_socket.sendall('ERROR: Login or password incorrect.\n'.encode('utf-8'))
                    else:
                        client_socket.sendall('SUCCESS: You have logged in successfully.\n'.encode('utf-8'))
                        auth_ok = True
                elif mode == 'REGISTER':
                    if user in users:
                        client_socket.sendall('ERROR: User already exists.\n'.encode('utf-8'))
                    else:
                        users[user] = hash_password(password)
                        with open(database, 'w', encoding='utf-8') as file:
                            json.dump(users, file, ensure_ascii=False, indent=4)
                        client_socket.sendall('SUCCESS: You have registered successfully.\n'.encode('utf-8'))
                        auth_ok = True
                else:
                    client_socket.sendall('ERROR: Incorrect mode.\n'.encode('utf-8'))

            if auth_ok:
                username = user
                break

            print(f'[WARN] Failed {mode} attempt #{attempts} for user {user} from {client_address}.')
            time.sleep(1.5)

        current_room = user_locations.get(username)

        with active_users_locks:
            active_users[username] = client_socket

        with history_lock:
            with open(messages_history, 'r', encoding='utf-8') as file:
                clean_lines = [line.strip().replace('"', '') for line in file if line.strip()]

        if clean_lines:
            for line in clean_lines:
                client_socket.sendall(f'{line}\n'.encode('utf-8'))

        client_socket.sendall(f'<END_OF_HISTORY>\n'.encode('utf-8'))

        with client_locks:
            clients.append(client_socket)

        broadcast(f'Client {username} joined the chat.', client_socket, current_room)
        print(f'Client {username} connected.')

        # main chat loop
        while True:
            data = client_socket.recv(1024)

            if not data:
                break

            message = data.decode('utf-8').strip()
            if not message:
                continue

            if message.startswith('/'):
                parts = message.split()
                command = parts[0].lower()
                args = parts[1:]
                process_command(client_socket, username, command, args)
                continue
            else:
                print(f'[{username}]: {message} [{datetime.now()}]')

            chat_message = f'[{username}]: {message} [{datetime.now()}]'
            current_room = user_locations.get(username)
            broadcast(chat_message, client_socket, current_room)

            with history_lock:
                if current_room:
                    room_file = room_histories_dir / f'room_history_{current_room}.jsonl'
                    with open(room_file, 'a', encoding='utf-8') as file:
                        file.write(json.dumps(chat_message, ensure_ascii=False) + '\n')
                else:
                    with open(messages_history, 'a', encoding='utf-8') as file:
                        file.write(json.dumps(chat_message, ensure_ascii=False) + '\n')

    except Exception as e:
        print(f'An error with client: {e}')
    finally:
        with client_locks:
            if client_socket in clients:
                clients.remove(client_socket)
        client_socket.close()

        if username:
            with active_users_locks:
                if username in active_users:
                    del active_users[username]

            with user_location_locks:
                actual_room = user_locations.get(username)
                if username in user_locations:
                    del user_locations[username]

            if actual_room:
                with room_locks:
                    if actual_room in active_rooms:
                        if username in active_rooms[actual_room]['members']:
                            active_rooms[actual_room]['members'].remove(username)

                            with open(rooms, 'w', encoding='utf-8') as file:
                                json.dump(active_rooms, file, ensure_ascii=False, indent=4)

            broadcast(f'User {username} left the chat.', None, actual_room)
            print(f'Client {username} disconnected.')
        else:
            print(f'Unauthenticated client {client_address} disconnected.')

def start_server():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST,PORT))
    server.listen()

    print(f'Server started with port: {PORT}')

    global start_time
    start_time = time.time()

    while True:
        client_socket, client_address = server.accept()
        client_thread = threading.Thread(target=handle_client, args=(client_socket, client_address))
        client_thread.start()

if __name__ == '__main__':
    start_server()