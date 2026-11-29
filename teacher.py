import queue
import socket as sc
import threading
import json
from ipaddress import ip_address
import hashlib
import hmac
import secrets
import ssl
import base64
import io
import time
import sys
from pathlib import Path
from datetime import datetime, timedelta, timezone
from tkinter import messagebox, ttk, filedialog, simpledialog
from PIL import Image, ImageTk
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

import customtkinter as ctk
import glass_ui as glass

ctk.set_appearance_mode("light")
glass.apply_theme()

student_events = queue.Queue()
server_events = queue.Queue()
SERVER_PORT = 47473
presence_events = queue.Queue()
connected_students = set()
students_names = {}

student_windows = {}
notification_history = []
overview_alerts = set()
overview_widgets = {}
overview_layout = None
OVERVIEW_PREVIEW_ROWS = 3
student_desktop_apps = {}
student_choices = {}

selected_student = None

window_choices = {}
selected_window = None
command_queues = {}
command_lock = threading.Lock()
command_results = queue.Queue()
icon_images = {}
rules_path = Path(__file__).resolve().parent / 'classroom_rules.json'
rules = {}
automatic_attempts = {}

rooms_path = rules_path.parent / '.classroom' / 'computer_rooms.json'
try:
    saved_rooms = json.loads(rooms_path.read_text(encoding='utf-8'))
    computer_rooms = {k: v for k, v in saved_rooms.items()
                      if isinstance(k, str) and isinstance(v, str) and v.strip()} if isinstance(saved_rooms, dict) else {}
except (OSError, ValueError):
    computer_rooms = {}


def room_for(address):
    name = students_names.get(address, '').strip()
    if not name:
        return 'Без кабинета'
    matches = [a for a in connected_students if students_names.get(a, '').strip().casefold() == name.casefold()]
    if len(matches) > 1:
        return 'Одинаковые имена'
    return computer_rooms.get(name.casefold(), 'Без кабинета')


def assign_computer_room(address):
    name = students_names.get(address, '').strip()
    if not name or room_for(address) == 'Одинаковые имена':
        messagebox.showinfo('Кабинет', 'Дождитесь имени компьютера. Имена одновременно подключённых компьютеров должны различаться.')
        return
    previous = computer_rooms.get(name.casefold(), '')
    room = simpledialog.askstring('Кабинет компьютера',
                                  f'Введите название кабинета для {name}. Пустое поле удалит назначение.',
                                  initialvalue=previous, parent=app)
    if room is None:
        return
    room = room.strip()
    if room in ('Все кабинеты', 'Выберите кабинет', 'Без кабинета', 'Одинаковые имена') or len(room) > 60:
        messagebox.showerror('Кабинет', 'Введите другое название длиной до 60 символов.')
        return
    updated = computer_rooms.copy()
    if room:
        updated[name.casefold()] = room
    else:
        updated.pop(name.casefold(), None)
    try:
        rooms_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = rooms_path.with_suffix('.tmp')
        temp_path.write_text(json.dumps(updated, ensure_ascii=False, indent=2), encoding='utf-8')
        temp_path.replace(rooms_path)
    except OSError as error:
        messagebox.showerror('Кабинет', f'Не удалось сохранить кабинет: {error}')
        return
    computer_rooms.clear()
    computer_rooms.update(updated)
    refresh_overview()


def group_scope():
    room = room_filter.get()
    if room == 'Выберите кабинет':
        return set()
    if room == 'Все кабинеты':
        return set(connected_students)
    return {address for address in connected_students if room_for(address) == room}


def select_group_room(_choice):
    refresh_overview()



def load_rules():
    """Правила сохраняются локально и после перезапуска выключены."""
    try:
        data = json.loads(rules_path.read_text(encoding='utf-8'))
        return {name: False for name in data if isinstance(name, str)} if isinstance(data, list) else {}
    except (OSError, ValueError):
        return {}


rules = load_rules()


def save_rules():
    rules_path.write_text(json.dumps(list(rules), ensure_ascii=False, indent=2), encoding='utf-8')


def make_server_context():
    """Создать постоянный сертификат и подготовить публичную копию для учеников."""
    directory = Path(__file__).resolve().parent / '.classroom'
    directory.mkdir(exist_ok=True)
    cert_file, key_file = directory / 'teacher-cert.pem', directory / 'teacher-key.pem'
    if not cert_file.exists() and not key_file.exists():
        if getattr(sys, 'frozen', False) and (directory.parent / 'teacher-public.pem').exists():
            raise ValueError('Сначала нажмите «Импортировать ключ класса» и выберите папку .classroom с исходного компьютера преподавателя.')
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Classroom teacher')])
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=3650))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .sign(key, hashes.SHA256()))
        key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    if not cert_file.exists() or not key_file.exists():
        raise ValueError('Не найдена пара файлов сертификата. Восстановите её из резервной копии.')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert_file, key_file)
    # Ученические компьютеры получают эту публичную копию вместе с программой.
    public_file = directory.parent / "teacher-public.pem"
    certificate = cert_file.read_bytes()
    if not public_file.exists() or public_file.read_bytes() != certificate:
        public_file.write_bytes(certificate)
    return context


def import_class_key():
    """Импортировать существующий ключ класса из доверенной папки."""
    if start_button.cget('state') == 'disabled':
        messagebox.showinfo('Ключ класса', 'Закройте и снова откройте программу перед импортом ключа.')
        return
    folder = filedialog.askdirectory(title='Выберите папку .classroom с ключом преподавателя')
    if not folder:
        return
    try:
        source = Path(folder)
        certificate = (source / 'teacher-cert.pem').read_bytes()
        private_key = (source / 'teacher-key.pem').read_bytes()
        cert = x509.load_pem_x509_certificate(certificate)
        key = serialization.load_pem_private_key(private_key, password=None)
        if cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo) != key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo):
            raise ValueError('Сертификат и закрытый ключ не соответствуют друг другу.')
        trusted = Path(__file__).resolve().parent / 'teacher-public.pem'
        if trusted.exists() and x509.load_pem_x509_certificate(trusted.read_bytes()).fingerprint(hashes.SHA256()) != cert.fingerprint(hashes.SHA256()):
            raise ValueError('Этот ключ не соответствует комплекту ученика.')
        directory = Path(__file__).resolve().parent / '.classroom'
        directory.mkdir(exist_ok=True)
        if (directory / 'teacher-key.pem').exists():
            raise ValueError('Ключ класса уже существует. Обратитесь к администратору для переноса.')
        (directory / 'teacher-key.pem').write_bytes(private_key)
        (directory / 'teacher-cert.pem').write_bytes(certificate)
        status_label.configure(text='Ключ класса загружен. Можно запускать сервер.')
    except (OSError, ValueError, TypeError) as error:
        messagebox.showerror('Ключ класса', str(error))


def local_addresses():
    try:
        addresses = {info[4][0] for info in sc.getaddrinfo(sc.gethostname(), None, sc.AF_INET)}
        return ', '.join(sorted(address for address in addresses if not address.startswith('127.'))) or 'узнайте IPv4 командой ipconfig'
    except OSError:
        return 'узнайте IPv4 командой ipconfig'


def refresh_rules():
    """Обновить строки и сохранить выбранное правило."""
    selected = rules_tree.selection()
    for row_id in rules_tree.get_children():
        if row_id not in rules:
            rules_tree.delete(row_id)
    for name, enabled in sorted(rules.items()):
        text = f"{'● Включено' if enabled else '○ Выключено'}     {name}"
        if rules_tree.exists(name):
            rules_tree.item(name, text=text)
        else:
            rules_tree.insert('', 'end', iid=name, text=text)
    if selected and rules_tree.exists(selected[0]):
        rules_tree.selection_set(selected[0])
    rule_status.configure(text='Выберите правило в списке' if rules else 'Правил пока нет')


def add_rule():
    if not selected_window or not selected_window.get('exe'):
        messagebox.showinfo('Правила', 'Выберите окно, для которого удалось определить приложение.')
        return
    name = selected_window['exe'].casefold()
    if name in {'explorer.exe', 'winlogon.exe', 'csrss.exe', 'dwm.exe', 'services.exe', 'systemsettings.exe'}:
        messagebox.showwarning('Правила', 'Для этого системного приложения автоматическое закрытие недоступно.')
        return
    if name in rules:
        messagebox.showinfo('Правила', f'Правило для {name} уже добавлено.')
        return
    if not messagebox.askyesno('Новое правило', f'Добавить {name}? Правило будет выключено до вашего включения.'):
        return
    rules[name] = False
    save_rules()
    refresh_rules()
    rules_tree.selection_set(name)
    rules_tree.see(name)


def change_rule(action):
    selection = rules_tree.selection()
    if not selection or selection[0] not in rules:
        messagebox.showinfo('Правила', 'Выберите приложение в списке правил.')
        return
    name = selection[0]
    if action == 'on' and not messagebox.askyesno('Включить правило', f'Автоматически запрашивать закрытие {name} на всех подключённых компьютерах? Несохранённые данные могут быть потеряны.'):
        return
    if action == 'delete':
        del rules[name]
    else:
        rules[name] = action == 'on'
    save_rules()
    refresh_rules()


def enforce_rules(address, windows):
    """Не чаще раза в 15 секунд отправлять запрос одному выбранному окну."""
    now = time.monotonic()
    for window in windows:
        name = window.get('exe', '')
        if not isinstance(name, str) or not rules.get(name.casefold()):
            continue
        key = (address, window.get('handle'), window.get('pid'))
        if now - automatic_attempts.get(key, 0) < 15:
            continue
        command = {'action': 'close', 'handle': window.get('handle'), 'pid': window.get('pid'), 'title': window.get('title')}
        with command_lock:
            commands = command_queues.get(address)
            if commands is None:
                return
            try:
                commands.put_nowait(command)
            except queue.Full:
                return
        automatic_attempts[key] = now
        action_status.configure(text=f'Автоправило: запрос на закрытие {name} отправлен')
        return

def create_proof(access_code,message):
    key_bytes = access_code.encode("utf-8")
    message_bytes = message.encode("utf-8")

    result = hmac.new(
        key_bytes,
        message_bytes,
        hashlib.sha256
    )

    proof = result.hexdigest()

    return proof


def authenticate_student(connection, incoming, access_code):
    challenge = secrets.token_hex(32)

    connection.sendall((challenge + "\n").encode("ascii"))

    student_proof_bytes = incoming.readline(66)

    expected_proof = create_proof(access_code,"student:"+challenge)
    expected_bytes = (expected_proof + "\n").encode("ascii")

    if not hmac.compare_digest(student_proof_bytes,expected_bytes):
        return False

    teacher_proof = create_proof(access_code,"teacher:" + challenge)

    connection.sendall((teacher_proof + "\n").encode("ascii"))

    return True


def select_window(event=None):
    """Запомнить выбранное окно из постоянно видимого списка."""
    global selected_window
    selection = windows_tree.selection()
    selected_window = window_choices.get(selection[0]) if selection else None
    if selected_window:
        action_status.configure(text=f"Выбрано: {selected_window['title']}")
    close_button.configure(state="normal" if selected_window else "disabled")
        # ...пока выводим его данные в консоль для проверки.



def update_window_menu():
    """Обновить только изменившиеся строки, сохранив выбор и прокрутку."""
    global selected_window
    windows = student_windows.get(selected_student, [])
    new_choices = {}
    for window in windows:
        title = window.get("title")
        handle, pid = window.get("handle"), window.get("pid")
        if isinstance(title, str) and type(handle) is int and type(pid) is int:
            row_id = f"{handle}:{pid}"
            new_choices[row_id] = window

    old_selection = windows_tree.selection()
    glass.sync_rows(windows_tree, {
        row_id: (window['title'], icon_images.get(window.get('icon_id')))
        for row_id, window in new_choices.items()
    })

    window_choices.clear()
    window_choices.update(new_choices)
    selected_window = window_choices.get(old_selection[0]) if old_selection else None
    button_state = "normal" if selected_window else "disabled"
    if close_button.cget("state") != button_state:
        close_button.configure(state=button_state)
    count = len(new_choices)
    if selected_student is None:
        caption = "Выберите компьютер"
    elif selected_student not in student_windows:
        caption = "Ожидание списка окон…"
    else:
        caption = f"Открытых окон: {count}. Выберите строку для закрытия."
    if windows_caption.cget("text") != caption:
        windows_caption.configure(text=caption)




def show_selected_windows():
    """Обновить список окон выбранного подключения."""
    update_window_menu()
        # Показываем преподавателю только заголовок.


def select_student(choice):
    """Переключить компьютер и сбросить выбор окна прежнего ученика."""
    global selected_student, selected_window
    address = student_choices.get(choice)
    if address != selected_student:
        selected_student = address
        selected_window = None
        windows_tree.selection_remove(*windows_tree.selection())
        desktop_tree.selection_remove(*desktop_tree.selection())
        action_status.configure(text="Выберите окно в списке")
    update_connected_list()


def update_desktop_apps():
    """Обновить строки ярлыков, не сбрасывая выбор и положение прокрутки."""
    apps = student_desktop_apps.get(selected_student, [])
    current = {item['id']: item for item in apps}
    glass.sync_rows(desktop_tree, {
        row_id: (item['name'], icon_images.get(item['icon_id']))
        for row_id, item in current.items()
    })
    if selected_student is None:
        desktop_caption.configure(text='Выберите компьютер')
    elif selected_student not in student_desktop_apps:
        desktop_caption.configure(text='Ожидание списка приложений…')
    else:
        desktop_caption.configure(text=f'Найдено ярлыков приложений: {len(current)}')
    select_desktop_app()


def select_desktop_app(event=None):
    selection = desktop_tree.selection()
    launch_button.configure(state='normal' if selection and selected_student in connected_students else 'disabled')


def request_app_launch():
    selection = desktop_tree.selection()
    address = selected_student
    if address not in connected_students or not selection:
        messagebox.showinfo('Запуск приложения', 'Выберите компьютер и приложение.')
        return
    chosen = next((item for item in student_desktop_apps.get(address, []) if item['id'] == selection[0]), None)
    if chosen is None:
        messagebox.showwarning('Запуск приложения', 'Ярлык больше недоступен. Выберите приложение снова.')
        return
    name = students_names.get(address, address[0])
    if not messagebox.askyesno('Запустить приложение', f"Запустить «{chosen['name']}» на компьютере {name}?"):
        return
    if address not in connected_students or chosen not in student_desktop_apps.get(address, []):
        messagebox.showwarning('Запуск приложения', 'Компьютер или ярлык уже недоступен.')
        return
    with command_lock:
        commands = command_queues.get(address)
        if commands is None:
            messagebox.showwarning('Запуск приложения', 'Компьютер уже отключился.')
            return
        try:
            commands.put_nowait({'action': 'launch', 'id': chosen['id']})
        except queue.Full:
            messagebox.showinfo('Запуск приложения', 'Предыдущий запрос ещё ожидает отправки.')
            return
    desktop_status.configure(text=f"Запрос на запуск «{chosen['name']}» ожидает отправки")


def update_connected_list():
    """Обновить меню компьютеров, только когда варианты изменились."""
    global selected_student, selected_window
    old_student = selected_student
    choices = {}
    for address in sorted(connected_students):
        ip_address, port = address
        name = students_names.get(address, "Получение имени…")
        choices[f"{name} — {ip_address}:{port}"] = address
    student_choices.clear()
    student_choices.update(choices)
    values = list(choices) or ["Нет подключений"]
    if student_menu.cget("values") != values:
        student_menu.configure(values=values)
    student_menu.configure(state="normal" if choices else "disabled")
    if desktop_student_menu.cget('values') != values:
        desktop_student_menu.configure(values=values)
    desktop_student_menu.configure(state='normal' if choices else 'disabled')
    if not choices:
        selected_student = None
    elif selected_student not in connected_students:
        selected_student = next(iter(choices.values()))
    if selected_student != old_student:
        selected_window = None
        windows_tree.selection_remove(*windows_tree.selection())
        desktop_tree.selection_remove(*desktop_tree.selection())
    label = next((label for label, address in choices.items() if address == selected_student), "Нет подключений")
    if student_menu.get() != label:
        student_menu.set(label)
    if desktop_student_menu.get() != label:
        desktop_student_menu.set(label)
    connection_count.configure(text=f"Подключено: {len(choices)}")
    show_selected_windows()
    update_desktop_apps()


def check_student_events():
    """Обработать пачку сообщений и обновить интерфейс один раз."""
    names_changed = selected_changed = overview_changed = False
    for _ in range(12):
        try:
            address, computer_name, window_titles, icons, desktop_apps = student_events.get_nowait()
        except queue.Empty:
            break
        if address not in connected_students:
            continue
        icons_changed = False
        for icon_id, encoded in icons.items():
            if icon_id not in icon_images and isinstance(encoded, str) and len(encoded) < 30000:
                try:
                    raw = base64.b64decode(encoded, validate=True)
                    with Image.open(io.BytesIO(raw)) as image:
                        if image.size != (32, 32) or image.format != 'PNG':
                            continue
                        icon_images[icon_id] = ImageTk.PhotoImage(image.convert('RGBA'))
                        icons_changed = True
                except (ValueError, OSError):
                    pass
        if address in student_windows:
            previous = {(item['handle'], item['pid']): item for item in student_windows[address]}
            current = {(item['handle'], item['pid']): item for item in window_titles}
            for key, item in previous.items():
                if key not in current:
                    add_notification(computer_name, address, item, event='closed')
            for key, item in current.items():
                if key not in previous:
                    add_notification(computer_name, address, item)
                    overview_alerts.add(address)
        changed = (student_windows.get(address) != window_titles
                   or student_desktop_apps.get(address) != desktop_apps)
        name_changed = students_names.get(address) != computer_name
        names_changed |= name_changed
        selected_changed |= (address == selected_student and changed) or icons_changed
        overview_changed |= changed or name_changed or icons_changed
        students_names[address] = computer_name
        student_windows[address] = window_titles
        student_desktop_apps[address] = desktop_apps
        enforce_rules(address, window_titles)
    if names_changed:
        update_connected_list()
    elif selected_changed:
        update_window_menu()
        update_desktop_apps()
    if overview_changed and overview_tab.winfo_ismapped():
        refresh_overview()
    app.after(100, check_student_events)


def add_notification(computer_name, address, window=None, *, event='opened'):
    """Сохранить в истории и показать уведомление в углу экрана."""
    timestamp = time.strftime("%H:%M:%S")
    label = {'opened': 'Открыто окно', 'closed': 'Закрыто окно', 'disconnected': 'Компьютер отключился'}[event]
    detail = f"{label}: {window['title']}" if window else label
    room = room_for(address)
    message = f"{timestamp}  ·  {room}  ·  {computer_name} ({address[0]}:{address[1]})  ·  {detail}"
    row_id = notifications_tree.insert("", 0, text=message)
    window_key = (window['handle'], window['pid']) if window else None
    notification_history.append({"id": row_id, "address": address, "window": window_key,
                                 "computer": computer_name, "room": room, "title": detail})
    if len(notification_history) > 200:
        old = notification_history.pop(0)
        notifications_tree.delete(old["id"])
    preview = f"{room} · {computer_name} — {detail}"
    latest_notification.configure(text=preview)
    corner_notifications.post(preview)


def selected_notification():
    selection = notifications_tree.selection()
    return next((item for item in notification_history if selection and item["id"] == selection[0]), None)


def open_notification_computer(event=None):
    item = selected_notification()
    if not item:
        return
    address = item["address"]
    if address not in connected_students:
        messagebox.showinfo("Компьютер отключён", "Этот компьютер уже отключился. Уведомление можно отметить прочитанным.")
        return
    if item['window'] is None:
        messagebox.showinfo('Компьютер отключён', 'Это уведомление относится к завершённому подключению.')
        return
    choice = next((label for label, value in student_choices.items() if value == address), None)
    if choice is None:
        return
    select_student(choice)
    content.show_page(0)
    row_id = f"{item['window'][0]}:{item['window'][1]}"
    if windows_tree.exists(row_id):
        windows_tree.selection_set(row_id)
        windows_tree.see(row_id)
        select_window()
    else:
        action_status.configure(text="Окно из уведомления уже закрыто")


def mark_notification_read():
    item = selected_notification()
    if not item:
        return
    notifications_tree.delete(item["id"])
    notification_history.remove(item)
    if notification_history:
        last = notification_history[-1]
        latest_notification.configure(text=f"{last['room']} · {last['computer']} — {last['title']}")
    else:
        latest_notification.configure(text="Новых уведомлений пока нет")


def clear_notifications():
    notification_history.clear()
    notifications_tree.delete(*notifications_tree.get_children())
    latest_notification.configure(text="Новых уведомлений пока нет")


def handle_student(connection, address,access_code, tls_context):
    """Обрабатывать сообщения одного клиента до отключения или ошибки.

    connection — сокет клиента; address — кортеж его IP-адреса и порта.
    Данные интерфейса передаются в основной поток через очереди.
    """
    print("Подключился компьютер:", address)
    authenticated = False
    commands = queue.Queue(maxsize=100)

    try:
        connection.settimeout(10)
        connection = tls_context.wrap_socket(connection, server_side=True)
        with connection.makefile("rb") as incoming:
            if not authenticate_student(connection, incoming, access_code):
                print("Неверный код доступа:",address)
                return
            authenticated = True
            with command_lock:
                command_queues[address] = commands
            presence_events.put(("connected",address))
            while True:
                message_bytes = incoming.readline(65537)

                if not message_bytes:
                    print("Ученик отключился:",address)
                    break

                if len(message_bytes) > 65536:
                    print("ообщение слишком большое:",address)
                    break

                if not message_bytes.endswith(b"\n"):
                    print("Сообщение получено не полностью:",address)
                    break

                message = message_bytes.decode("utf-8")
                data = json.loads(message)

                if not isinstance(data,dict):
                    print("Получен неверный формат данных:",address)
                    break

                computer_name = data.get("computer_name")
                window_titles = data.get("windows")

                if not isinstance(computer_name,str):
                    print("Не получено имя компьютера:",address)
                    break

                if not isinstance(window_titles,list):
                    print("не получен списко окон:",address)
                    break

                if len(window_titles) > 500 or not all(
                    isinstance(window, dict)
                    and isinstance(window.get('title'), str) and len(window['title']) <= 2048
                    and type(window.get('handle')) is int and type(window.get('pid')) is int
                    and isinstance(window.get('exe', ''), str) and len(window.get('exe', '')) <= 260
                    and isinstance(window.get('icon_id', ''), str) and len(window.get('icon_id', '')) <= 64
                    for window in window_titles
                ):
                    # Проверяем, что каждый элемент списка является словарём.

                    print("Список окон содержит неверные данные:", address)
                    # Сообщаем об ошибке в консоль.

                    break
                    # Прекращаем обработку этого подключения.

                icons = data.get('icons', {})
                if not isinstance(icons, dict) or len(icons) > 4 or not all(isinstance(k, str) and len(k) <= 64 for k in icons):
                    break
                desktop_apps = data.get('desktop_apps', [])
                if not isinstance(desktop_apps, list) or len(desktop_apps) > 100 or not all(
                    isinstance(item, dict)
                    and isinstance(item.get('id'), str) and len(item['id']) == 64
                    and isinstance(item.get('name'), str) and 0 < len(item['name']) <= 160
                    and isinstance(item.get('icon_id'), str) and len(item['icon_id']) == 64
                    for item in desktop_apps
                ):
                    print('Получен неверный список приложений:', address)
                    break
                student_events.put((address, computer_name, window_titles, icons, desktop_apps))
                result = data.get("close_result")
                if isinstance(result, str) and len(result) <= 500:
                    command_results.put((address, result))
                try:
                    command = commands.get_nowait()
                except queue.Empty:
                    command = {"action": "wait"}
                reply = json.dumps(command, ensure_ascii=False) + "\n"
                connection.sendall(reply.encode("utf-8"))

    except (OSError,UnicodeDecodeError,json.JSONDecodeError) as error:
        print("Ошибка при обмене с учеником:",address,error)
    finally:
        connection.close()
        if authenticated:
            with command_lock:
                command_queues.pop(address, None)
            presence_events.put(("disconnected",address))
        print("Соединение закрыто:",address)


def wait_for_students(access_code):
    """Принимать локальные TCP-подключения и запускать поток для каждого клиента."""
    try:
        tls_context = make_server_context()
        with sc.socket(sc.AF_INET,sc.SOCK_STREAM) as server_socket:
            server_socket.bind(("0.0.0.0", SERVER_PORT))
            server_socket.listen()
            server_events.put(("started", f"Адрес: {local_addresses()} · порт {SERVER_PORT}"))
            print("Сервер ожидает подключения...")

            while True:
                connection, address = server_socket.accept()
                student_thread = threading.Thread(
                    target=handle_student,
                    args=(connection,address,access_code,tls_context),
                    daemon=True
                )

                student_thread.start()

    except (OSError, ValueError) as error:
        print("Ошибка сервера:",error)
        server_events.put(("error", f"Не удалось запустить сервер: {error}"))


def start_server():
    access_code = code_entry.get()

    if access_code == "":
        status_label.configure(text="Введите код доступа")
    elif len(access_code) < 12:
        status_label.configure(text="Код должен содержать не менее 12 символов")
    else:
        server_thread = threading.Thread(
            target = wait_for_students,
            args=(access_code,),
            daemon=True
        )
        status_label.configure(text="Сервер запускается - проверьте консоль")
        start_button.configure(state="disabled")
        server_thread.start()


def check_server_events():
    """Показать результат запуска сервера и разрешить повтор при ошибке."""
    try:
        event_type, message = server_events.get_nowait()
    except queue.Empty:
        pass
    else:
        status_label.configure(text=message)
        if event_type == "error":
            start_button.configure(state="normal")
    app.after(100, check_server_events)


def check_presence_events():
    try:
        event_type, address = presence_events.get_nowait()
    except queue.Empty:
        pass
    else:
        if event_type == "connected":
            connected_students.add(address)
        elif event_type == "disconnected":
            if address in connected_students:
                name = students_names.get(address) or address[0]
                add_notification(name, address, event='disconnected')
            connected_students.discard(address)
            students_names.pop(address, None)
            student_windows.pop(address, None)
            student_desktop_apps.pop(address, None)
            overview_alerts.discard(address)
        update_connected_list()
        if overview_tab.winfo_ismapped():
            refresh_overview()
    app.after(100, check_presence_events)


def request_selected_close():
    """Поставить запрос для выбранного ученика после подтверждения."""
    if selected_student not in connected_students or selected_window is None:
        messagebox.showinfo("Закрытие окна", "Сначала выберите компьютер и окно.")
        return
    address = selected_student
    window = selected_window.copy()
    if window not in student_windows.get(address, []):
        messagebox.showwarning("Закрытие окна", "Список изменился. Выберите окно ещё раз.")
        return
    title = window.get("title", "Окно")
    if not messagebox.askyesno("Закрыть окно", f"Отправить запрос на закрытие окна «{title}»?"):
        return
    if address not in connected_students or window not in student_windows.get(address, []):
        messagebox.showwarning("Закрытие окна", "Компьютер или окно больше недоступны.")
        return
    command = {"action": "close", "handle": window.get("handle"),
               "pid": window.get("pid"), "title": title}
    with command_lock:
        commands = command_queues.get(address)
        if commands is None:
            messagebox.showwarning("Закрытие окна", "Компьютер уже отключился.")
            return
        try:
            commands.put_nowait(command)
        except queue.Full:
            messagebox.showinfo("Закрытие окна", "Предыдущий запрос ещё ожидает отправки.")
            return
    action_status.configure(text="Запрос ожидает отправки выбранному компьютеру")


def check_command_results():
    """Показать результат выполнения запроса из очереди интерфейса."""
    try:
        address, result = command_results.get_nowait()
    except queue.Empty:
        pass
    else:
        action_status.configure(text=f"{address[0]}:{address[1]} — {result}")
        desktop_status.configure(text=f"{address[0]}:{address[1]} — {result}")
        if not group_log.winfo_manager():
            group_log.pack(fill='x', pady=4)
        group_log.configure(state='normal')
        group_log.insert('end', f"{address[0]}:{address[1]} — {result}\n")
        group_log.see('end')
        group_log.configure(state='disabled')
    app.after(100, check_command_results)


def common_apps():
    """Найти доступные действия и компьютеры, на которых их можно выполнить."""
    targets = {}
    for address in group_scope():
        for window in student_windows.get(address, []):
            name = window.get('exe', '').strip().casefold()
            if name:
                targets.setdefault(('close', name), set()).add(address)
        counts = {}
        for item in student_desktop_apps.get(address, []):
            name = item['name'].strip().casefold()
            counts[name] = counts.get(name, 0) + 1
        for name, count in counts.items():
            if name and count == 1:
                targets.setdefault(('launch', name), set()).add(address)

    choices = {}
    for (action, name), addresses in sorted(targets.items()):
        label = 'Закрыть окна' if action == 'close' else 'Запустить ярлык'
        text = f"{label} · {name} ({len(addresses)} из {len(group_scope())})"
        choices[text] = (action, name, frozenset(addresses))
    return choices


def scroll_overview_windows(event):
    event.widget.yview_scroll(-int(event.delta / 120), 'units')
    return 'break'


def refresh_overview():
    global common_choices
    for address in overview_widgets.keys() - connected_students:
        overview_widgets.pop(address)[0].destroy()
    for address in sorted(connected_students):
        if address not in overview_widgets:
            card = glass.card(overview_cards)
            card.configure(height=200)
            card.pack_propagate(False)
            button = ctk.CTkButton(card, anchor='w', fg_color='transparent', text_color=glass.TEXT,
                                   hover_color='#eee8f7', width=0, height=30,
                                   font=ctk.CTkFont(size=13, weight='bold'),
                                   command=lambda a=address: open_overview_computer(a))
            button.pack(fill='x', padx=8, pady=(5, 0))
            room_button = ctk.CTkButton(card, anchor='w', height=22, width=0,
                                        fg_color='transparent', hover_color='#eee8f7',
                                        text_color=glass.MUTED, font=ctk.CTkFont(size=11),
                                        command=lambda a=address: assign_computer_room(a))
            room_button.pack(fill='x', padx=12)
            footer_row = ctk.CTkFrame(card, fg_color='transparent', height=24)
            footer_row.pack(side='bottom', fill='x', padx=8, pady=(0, 4))
            footer_row.pack_propagate(False)
            read_button = ctk.CTkButton(footer_row, text='Прочитано', width=76, height=22,
                                        fg_color='#f9e7ad', hover_color='#f0d78d', text_color='#5e4714',
                                        font=ctk.CTkFont(size=11),
                                        command=lambda a=address: acknowledge_overview_alert(a))
            footer = ctk.CTkLabel(footer_row, text_color=glass.MUTED, anchor='w', height=22,
                                  font=ctk.CTkFont(size=11))
            footer.pack(side='left', padx=(4, 0))
            list_frame = ctk.CTkFrame(card, fg_color='transparent', corner_radius=0)
            list_frame.pack(fill='both', expand=True, padx=8, pady=(3, 3))
            tree = ttk.Treeview(list_frame, show='tree', style='Overview.Classroom.Treeview',
                                selectmode='none', takefocus=False, height=OVERVIEW_PREVIEW_ROWS)
            glass.scroll_list(tree)
            tree.bind('<MouseWheel>', scroll_overview_windows)
            tree.bind('<Button-1>', lambda event, a=address: open_overview_computer(a) or 'break')
            overview_widgets[address] = card, button, footer, tree, read_button, room_button, None
        card, button, footer, tree, read_button, room_button, previous = overview_widgets[address]
        windows = student_windows.get(address)
        rows = {
            f"{w['handle']}:{w['pid']}": (w['title'], icon_images.get(w.get('icon_id')))
            for w in (windows or [])
        }
        name = students_names.get(address, 'Компьютер')
        title = name if len(name) <= 22 else name[:21] + '…'
        alert = address in overview_alerts
        count = len(windows) if windows is not None else None
        room = room_for(address)
        signature = (title, alert, count, room, rows)
        if signature == previous:
            continue
        overview_widgets[address] = card, button, footer, tree, read_button, room_button, signature
        card.configure(fg_color='#fff8dc' if alert else glass.PANEL,
                       border_color='#c69a27' if alert else glass.RIM)
        button.configure(text=title)
        room_button.configure(text=f'Кабинет: {room[:20]}')
        glass.sync_rows(tree, rows)
        if count is None:
            summary = 'Список загружается…'
        elif count == 0:
            summary = 'Нет открытых окон'
        else:
            summary = f'Окон: {count}'
        if alert:
            read_button.pack(side='right')
            footer.configure(text='Новое окно', text_color='#765b13')
        else:
            read_button.pack_forget()
            footer.configure(text=summary, text_color=glass.MUTED)
    layout_overview()
    room_values = ['Выберите кабинет', 'Все кабинеты', 'Без кабинета']
    room_values.extend(sorted(set(computer_rooms.values()), key=str.casefold))
    if room_filter.cget('values') != room_values:
        selected_room = room_filter.get()
        room_filter.configure(values=room_values)
        if selected_room not in room_values:
            room_filter.set('Выберите кабинет')
    previous_choice = common_choices.get(common_menu.get())
    common_choices = common_apps()
    values = list(common_choices) or ['Нет доступных приложений']
    if common_menu.cget('values') != values:
        current = next((label for label, choice in common_choices.items()
                        if previous_choice and choice[:2] == previous_choice[:2]), values[0])
        common_menu.configure(values=values, state='normal' if common_choices else 'disabled')
        common_menu.set(current)



def layout_overview(event=None):
    """Переложить карточки при изменении ширины или состава класса."""
    global overview_layout
    width = event.width if event else overview_cards.winfo_width()
    columns = max(1, min(4, int(width // overview_cards._apply_widget_scaling(200))))
    addresses = tuple(sorted(overview_widgets))
    layout = (columns, addresses)
    if layout == overview_layout:
        return
    if overview_layout is None or overview_layout[0] != columns:
        for column in range(4):
            overview_cards.grid_columnconfigure(column, weight=int(column < columns),
                                                uniform='computers' if column < columns else '')
    overview_layout = layout
    if not addresses:
        overview_empty.grid(row=0, column=0, columnspan=columns, sticky='ew', pady=20)
        return
    overview_empty.grid_remove()
    for index, address in enumerate(addresses):
        row, column = divmod(index, columns)
        overview_widgets[address][0].grid(row=row, column=column, sticky='nsew', padx=5, pady=5)


def open_overview_computer(address):
    overview_alerts.discard(address)
    choice = next((name for name, value in student_choices.items() if value == address), None)
    if choice:
        select_student(choice)
        content.show_page(0)
    refresh_overview()


def acknowledge_overview_alert(address):
    """Снять отметку с карточки и оставить текущий раздел открытым."""
    if address in overview_alerts:
        overview_alerts.discard(address)
        refresh_overview()


def run_group_action():
    choice = common_choices.get(common_menu.get())
    if not choice:
        return
    action, name, addresses = choice
    connected = frozenset(connected_students)
    selected_room = room_filter.get()
    if common_apps().get(common_menu.get()) != choice:
        messagebox.showinfo('Весь класс', 'Списки изменились. Выберите приложение заново.')
        refresh_overview()
        return

    def computer_label(address):
        return f"{students_names.get(address, 'Компьютер')} ({address[0]}:{address[1]})"

    included = '\n'.join(computer_label(address) for address in sorted(addresses))
    excluded = '\n'.join(computer_label(address) for address in sorted(group_scope() - addresses))
    snapshots = {
        address: (list(student_windows.get(address, [])) if action == 'close'
                  else list(student_desktop_apps.get(address, [])))
        for address in addresses
    }
    description = 'закрытие окон' if action == 'close' else 'запуск ярлыка'
    scope = frozenset(group_scope())
    message = f"Кабинет: {selected_room}\nЗапросить {description} «{name}» на {len(addresses)} из {len(scope)} компьютеров?\n\nПолучат запрос:\n{included}"
    if excluded:
        message += f"\n\nПропущены (нет подходящего окна или однозначного ярлыка, либо список ещё загружается):\n{excluded}"
    if action == 'close':
        message += '\n\nПри закрытии возможна потеря несохранённых данных.'
    else:
        message += '\n\nОдинаковые названия ярлыков могут относиться к разным программам.'
    if not messagebox.askyesno('Весь класс', message):
        return
    current_snapshots = {
        address: (student_windows.get(address, []) if action == 'close'
                  else student_desktop_apps.get(address, []))
        for address in addresses
    }
    if (connected != connected_students or selected_room != room_filter.get() or scope != group_scope()
            or common_apps().get(common_menu.get()) != choice
            or snapshots != current_snapshots):
        messagebox.showwarning('Весь класс', 'Состав класса или список приложений изменился. Повторите выбор.')
        refresh_overview()
        return

    queued, skipped = 0, 0
    with command_lock:
        for address in addresses:
            if action == 'close':
                commands = [{'action': 'close', 'handle': w['handle'], 'pid': w['pid'], 'title': w['title']}
                            for w in student_windows.get(address, []) if w.get('exe', '').strip().casefold() == name]
            else:
                commands = [{'action': 'launch', 'id': item['id']} for item in student_desktop_apps.get(address, [])
                            if item['name'].strip().casefold() == name]
            target = command_queues.get(address)
            for command in commands:
                try:
                    if target is None:
                        raise queue.Full
                    target.put_nowait(command)
                    queued += 1
                except queue.Full:
                    skipped += 1
    group_status.configure(text=f'Запросов в очереди: {queued} · Не удалось поставить: {skipped}. Результаты появятся ниже.')


common_choices = {}


app = ctk.CTk()
app.title("Класс — панель преподавателя")
app.geometry("1120x760")
app.minsize(850, 650)
app.configure(fg_color=glass.NIGHT)

style = ttk.Style(app)
style.theme_use("clam")
style.configure("Classroom.Treeview", background=glass.INK, fieldbackground=glass.INK,
                foreground=glass.TEXT, borderwidth=0, rowheight=36, font=("Segoe UI", 11))
style.layout("Classroom.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
style.map("Classroom.Treeview", background=[("selected", "#e7dcf5")], foreground=[("selected", glass.TEXT)])
style.configure('Overview.Classroom.Treeview', rowheight=32, font=('Segoe UI', 10))

content = ctk.CTkFrame(app, fg_color="transparent")
content.pack(fill="both", expand=True)
workspace, pages = glass.navigation(
    content, ("Окна учеников", "Приложения", "Правила", "Уведомления", "Весь класс")
)
main_tab, desktop_tab, rules_tab, notifications_tab, overview_tab = pages
latest_notification = glass.status_line(workspace, "Новых уведомлений пока нет", before=main_tab)
corner_notifications = glass.CornerNotifications(app)

server_card = glass.card(main_tab)
server_card.pack(fill="x", pady=(0, 12))
ctk.CTkLabel(server_card, text="Сервер класса", font=ctk.CTkFont(size=16, weight="bold"), anchor="w").pack(fill="x", padx=18, pady=(12, 3))
server_row = ctk.CTkFrame(server_card, fg_color="transparent")
server_row.pack(fill="x", padx=18, pady=(4, 4))
code_entry = ctk.CTkEntry(server_row, placeholder_text="Код доступа (не менее 12 символов)", show="*", height=36)
code_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
start_button = ctk.CTkButton(server_row, text="Запустить сервер", command=start_server, height=36)
start_button.pack(side="left")
ctk.CTkButton(server_card, text='Импортировать ключ класса', command=import_class_key,
              fg_color='#eee7f8', hover_color='#dfd2ef', text_color=glass.TEXT, border_width=1,
              border_color=glass.RIM, width=220).pack(anchor='w', padx=18, pady=(3, 3))
status_label = glass.status_line(server_card, "Сервер не запущен", padx=18, pady=(0, 10))
student_card = glass.card(main_tab)
student_card.pack(fill="x", pady=(0, 12))
student_header = ctk.CTkFrame(student_card, fg_color="transparent")
student_header.pack(fill="x", padx=18, pady=(10, 4))
ctk.CTkLabel(student_header, text="Компьютер", font=ctk.CTkFont(size=16, weight="bold")).pack(side="left")
connection_count = ctk.CTkLabel(student_header, text="Подключено: 0", text_color=glass.MUTED)
connection_count.pack(side="right")
student_menu = ctk.CTkOptionMenu(student_card, values=["Нет подключений"], command=select_student,
                                 state="disabled", height=36)
student_menu.pack(fill="x", padx=18, pady=(3, 14))
student_menu.set("Нет подключений")

window_card = glass.card(main_tab)
window_card.pack(fill="both", expand=True)
ctk.CTkLabel(window_card, text="Открытые окна", font=ctk.CTkFont(size=16, weight="bold"), anchor="w").pack(fill="x", padx=18, pady=(12, 0))
windows_caption = ctk.CTkLabel(window_card, text="Выберите компьютер", text_color=glass.MUTED, anchor="w")
windows_caption.pack(fill="x", padx=18, pady=(0, 8))
list_frame = ctk.CTkFrame(window_card, fg_color="transparent")
windows_tree = ttk.Treeview(list_frame, show="tree", selectmode="browse", style="Classroom.Treeview")
scrollbar = glass.scroll_list(windows_tree)
windows_tree.bind("<<TreeviewSelect>>", select_window)
action_row = ctk.CTkFrame(window_card, fg_color="transparent")
close_button = ctk.CTkButton(action_row, text="Закрыть выбранное окно", command=request_selected_close,
                             state="disabled", fg_color="#b35c20", hover_color="#994a15", height=36)
close_button.pack(side="left")
ctk.CTkButton(action_row, text="Добавить в правила", command=add_rule, height=36).pack(side='left', padx=10)
action_status = glass.status_line(window_card, "Выберите окно в списке", two_lines=True,
                                 side="bottom", padx=18, pady=(0, 8))
action_row.pack(side="bottom", fill="x", padx=18, pady=(12, 4))
list_frame.pack(fill="both", expand=True, padx=18)

desktop_card = glass.card(desktop_tab)
desktop_card.pack(fill='both', expand=True, pady=(10, 0))
ctk.CTkLabel(desktop_card, text='Приложения с рабочего стола', font=ctk.CTkFont(size=18, weight='bold'), anchor='w').pack(fill='x', padx=18, pady=(14, 4))
ctk.CTkLabel(desktop_card, text='Выберите компьютер и приложение, затем подтвердите запуск.', text_color=glass.MUTED, anchor='w').pack(fill='x', padx=18, pady=(0, 8))
desktop_student_menu = ctk.CTkOptionMenu(desktop_card, values=['Нет подключений'], command=select_student, state='disabled', height=36)
desktop_student_menu.pack(fill='x', padx=18)
desktop_student_menu.set('Нет подключений')
desktop_caption = ctk.CTkLabel(desktop_card, text='Выберите компьютер', text_color=glass.MUTED, anchor='w')
desktop_caption.pack(fill='x', padx=18, pady=(8, 4))
desktop_list_frame = ctk.CTkFrame(desktop_card, fg_color='transparent')
desktop_action_row = ctk.CTkFrame(desktop_card, fg_color='transparent')
desktop_status = glass.status_line(desktop_card, "Выберите приложение в списке", two_lines=True,
                                  side="bottom", padx=18, pady=(0, 8))
desktop_action_row.pack(side='bottom', fill='x', padx=18, pady=(12, 4))
launch_button = ctk.CTkButton(desktop_action_row, text='Запустить выбранное приложение', command=request_app_launch, state='disabled', height=36)
launch_button.pack(side='left')
desktop_tree = ttk.Treeview(desktop_list_frame, show='tree', selectmode='browse', style='Classroom.Treeview')
desktop_scrollbar = glass.scroll_list(desktop_tree)
desktop_tree.bind('<<TreeviewSelect>>', select_desktop_app)
desktop_list_frame.pack(fill='both', expand=True, padx=18)

rules_card = glass.card(rules_tab)
rules_card.pack(fill='x', pady=(10, 0))
ctk.CTkLabel(rules_card, text='Правила автоматического закрытия', font=ctk.CTkFont(size=16, weight='bold')).pack(anchor='w', padx=18, pady=(8, 0))
ctk.CTkLabel(rules_card, text='Выберите окно на первой вкладке и нажмите «Добавить в правила».', text_color=glass.MUTED).pack(anchor='w', padx=18)
ctk.CTkLabel(rules_card, text='Выберите строку и включите или выключите правило. Действует на всех учеников.', text_color=glass.MUTED).pack(anchor='w', padx=18)
ctk.CTkLabel(rules_card, text='После перезапуска правила выключены.', text_color=glass.MUTED).pack(anchor='w', padx=18)
rules_list = ctk.CTkFrame(rules_card, fg_color='transparent')
rules_list.pack(fill='x', padx=18, pady=8)
rules_tree = ttk.Treeview(rules_list, show='tree', selectmode='browse', height=5, style='Classroom.Treeview')
rules_scrollbar = glass.scroll_list(rules_tree)
rule_status = ctk.CTkLabel(rules_card, text='Выберите правило в списке', text_color=glass.MUTED, anchor='w')
rule_status.pack(fill='x', padx=18)
rules_row = ctk.CTkFrame(rules_card, fg_color='transparent')
rules_row.pack(fill='x', padx=18, pady=(0, 10))
for label, action in [('Включить', 'on'), ('Выключить', 'off'), ('Удалить', 'delete')]:
    ctk.CTkButton(rules_row, text=label, width=90, command=lambda value=action: change_rule(value)).pack(side='left', padx=3)
refresh_rules()

notifications_card = glass.card(notifications_tab)
notifications_card.pack(fill="both", expand=True, pady=(10, 0))
ctk.CTkLabel(notifications_card, text="События класса", font=ctk.CTkFont(size=18, weight="bold"),
             anchor="w").pack(fill="x", padx=18, pady=(14, 3))
ctk.CTkLabel(notifications_card, text="Открытие и закрытие окон, отключение компьютеров", text_color=glass.MUTED,
             anchor="w").pack(fill="x", padx=18, pady=(0, 8))
notification_actions = ctk.CTkFrame(notifications_card, fg_color="transparent")
notification_actions.pack(side="bottom", fill="x", padx=18, pady=14)
ctk.CTkButton(notification_actions, text="Открыть компьютер", command=open_notification_computer).pack(side="left", padx=(0, 8))
ctk.CTkButton(notification_actions, text="Прочитано", command=mark_notification_read).pack(side="left", padx=(0, 8))
ctk.CTkButton(notification_actions, text="Прочитано всё", command=clear_notifications).pack(side="left")
notifications_list = ctk.CTkFrame(notifications_card, fg_color="transparent")
notifications_list.pack(fill="both", expand=True, padx=18)
notifications_tree = ttk.Treeview(notifications_list, show="tree", selectmode="browse", style="Classroom.Treeview")
notifications_scrollbar = glass.scroll_list(notifications_tree)
notifications_tree.bind("<Double-1>", open_notification_computer)

overview_header = ctk.CTkFrame(overview_tab, fg_color='transparent')
overview_header.pack(fill='x', pady=(6, 5))
ctk.CTkLabel(overview_header, text='Общие приложения', font=ctk.CTkFont(size=16, weight='bold')).pack(anchor='w')
ctk.CTkLabel(overview_header, text='Доступные действия и количество компьютеров', text_color=glass.MUTED).pack(anchor='w')
room_filter = ctk.CTkOptionMenu(overview_header, values=['Выберите кабинет', 'Все кабинеты', 'Без кабинета'],
                                command=select_group_room)
room_filter.set('Выберите кабинет')
room_filter.pack(anchor='w', pady=(3, 2))
common_row = ctk.CTkFrame(overview_header, fg_color='transparent')
common_row.pack(fill='x', pady=4)
common_menu = ctk.CTkOptionMenu(common_row, values=['Нет доступных приложений'], state='disabled')
common_menu.pack(side='left', fill='x', expand=True, padx=(0, 8))
common_menu.set('Нет доступных приложений')
ctk.CTkButton(common_row, text='Выполнить для кабинета', command=run_group_action).pack(side='left')
group_status = ctk.CTkLabel(overview_header, text='Выберите приложение', text_color=glass.MUTED, anchor='w')
group_status.pack(fill='x')
group_log = ctk.CTkTextbox(overview_header, height=65, state='disabled')
ctk.CTkLabel(overview_tab, text='Компьютеры и открытые окна', font=ctk.CTkFont(size=15, weight='bold')).pack(anchor='w')
ctk.CTkLabel(overview_tab, text='Нажмите на кабинет в карточке, чтобы назначить его компьютеру.',
             text_color=glass.MUTED).pack(anchor='w')
overview_cards = ctk.CTkScrollableFrame(overview_tab, fg_color='transparent',
                                       scrollbar_button_color='#b2a0c9', scrollbar_button_hover_color='#8567ac')
overview_cards.pack(fill='both', expand=True, pady=(4, 0))
overview_empty = ctk.CTkLabel(overview_cards, text='Пока нет подключённых компьютеров', text_color=glass.MUTED)
overview_tab.on_show = refresh_overview
overview_cards.bind('<Configure>', layout_overview, add='+')
refresh_overview()

app.after(100, check_student_events)
app.after(100, check_presence_events)
app.after(100, check_command_results)
app.after(100, check_server_events)
app.mainloop()
