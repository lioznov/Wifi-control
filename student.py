import queue
import socket
import threading
import ctypes
import json
from ctypes import wintypes
import time
import hashlib
import hmac
import os
import sys
from pathlib import Path
from tkinter import simpledialog, messagebox
import ssl
import base64
import io
from PIL import Image
import pystray
import win32gui
import win32ui
import win32con
import win32cred
import pywintypes
import pythoncom
import win32com.client
from win32com.shell import shell, shellcon

import customtkinter as ctk
ctk.set_appearance_mode("light")


connection_results = queue.Queue()
SERVER_PORT = 47473
verified_access_code = None
retry_credentials = None
retry_timer = None
connecting = False
CREDENTIAL_TARGET = 'ClassroomMonitor/LastConnection'
tray_events = queue.Queue()
tray_icon = None
tray_ready = False
tray_hidden = False


def student_icon_path():
    return Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)) / 'student-icon.ico'


def start_tray():
    """Запустить значок Windows в отдельном потоке."""
    global tray_icon
    image = Image.open(student_icon_path()).convert('RGBA')

    def show_window(icon, item):
        tray_events.put('show')

    def ask_exit(icon, item):
        tray_events.put('exit')

    def run_icon():
        try:
            tray_icon.run(setup=lambda icon: (setattr(icon, 'visible', True), tray_events.put('ready')))
        except Exception as error:
            tray_events.put(('error', str(error)))

    tray_icon = pystray.Icon('classroom_student', image, 'Класс — компьютер ученика',
                            menu=pystray.Menu(pystray.MenuItem('Открыть', show_window, default=True),
                                              pystray.MenuItem('Закрыть программу', ask_exit)))
    threading.Thread(target=run_icon, daemon=True).start()


def check_tray_events():
    """Обрабатывать действия со значком только в основном потоке Tkinter."""
    global tray_ready, tray_hidden
    while True:
        try:
            event = tray_events.get_nowait()
        except queue.Empty:
            break
        if event == 'ready':
            tray_ready = True
        elif event == 'show':
            tray_hidden = False
            app.deiconify()
            app.lift()
            app.focus_force()
        elif event == 'exit':
            if tray_hidden:
                tray_hidden = False
                app.deiconify()
            app.lift()
            request_exit()
        elif isinstance(event, tuple) and event[0] == 'error':
            tray_ready = False
            status_label.configure(text=f'Значок в области уведомлений недоступен: {event[1]}')
            if tray_hidden:
                tray_hidden = False
                app.deiconify()
    app.after(100, check_tray_events)


def minimize_to_tray(event):
    """При сворачивании основного окна убрать его с панели задач."""
    if event.widget is app:
        app.after(100, hide_minimized_window)


def hide_minimized_window():
    global tray_hidden
    if tray_ready and app.state() == 'iconic':
        tray_hidden = True
        app.withdraw()


def load_connection():
    """Получить данные последнего успешного подключения из Windows."""
    try:
        credential = win32cred.CredRead(CREDENTIAL_TARGET, win32cred.CRED_TYPE_GENERIC)
        blob = credential['CredentialBlob']
        data = json.loads(blob.decode('utf-16-le') if isinstance(blob, bytes) else blob)
        if (isinstance(data, dict) and isinstance(data.get('address'), str) and data['address'].strip()
                and isinstance(data.get('code'), str) and len(data['code']) >= 12):
            return data['address'].strip(), data['code']
    except pywintypes.error as error:
        if error.winerror != 1168:  # Данные ещё не сохранены.
            connection_results.put(('notice', 'Windows не смогла прочитать сохранённые данные. Введите их заново.'))
    except (UnicodeError, ValueError, KeyError, TypeError):
        connection_results.put(('notice', 'Сохранённые данные повреждены. Введите адрес и код заново.'))
        pass
    return None


def save_connection(address, code):
    """Сохранить данные в диспетчере учётных данных текущего пользователя."""
    data = json.dumps({'address': address, 'code': code}, ensure_ascii=False)
    win32cred.CredWrite({'Type': win32cred.CRED_TYPE_GENERIC, 'TargetName': CREDENTIAL_TARGET,
                        'UserName': 'ClassroomMonitor', 'CredentialBlob': data,
                        'Persist': win32cred.CRED_PERSIST_LOCAL_MACHINE}, 0)


def desktop_shortcuts():
    """Найти обычные ярлыки приложений на личном и общем рабочем столе."""
    shortcuts = []
    paths = set()
    launcher = win32com.client.Dispatch('WScript.Shell')
    windows_shell = win32com.client.Dispatch('Shell.Application')
    apps_folder = windows_shell.NameSpace('shell:AppsFolder')
    for folder_id in (shellcon.CSIDL_DESKTOPDIRECTORY, shellcon.CSIDL_COMMON_DESKTOPDIRECTORY):
        try:
            folder = shell.SHGetFolderPath(0, folder_id, None, 0)
            entries = sorted(os.scandir(folder), key=lambda entry: entry.name.casefold())
            desktop_folder = windows_shell.NameSpace(folder)
        except (OSError, pythoncom.com_error):
            continue
        for entry in entries:
            try:
                if not entry.name.casefold().endswith('.lnk') or not entry.is_file(follow_symlinks=False):
                    continue
                path = os.path.abspath(entry.path)
                if path.casefold() in paths or entry.stat().st_size > 1024 * 1024:
                    continue
                with open(path, 'rb') as file:
                    digest = hashlib.sha256(file.read(1024 * 1024 + 1)).hexdigest()
                shortcut = launcher.CreateShortcut(path)
                target = os.path.expandvars(shortcut.TargetPath)
                if target:
                    if not os.path.isabs(target) or target.startswith('\\\\') or not target.casefold().endswith('.exe') or not os.path.isfile(target):
                        continue
                else:
                    # Некоторые ярлыки хранят ID приложения Windows вместо пути к exe.
                    desktop_item = desktop_folder.ParseName(entry.name) if desktop_folder else None
                    app_name = desktop_item.ExtendedProperty('System.Link.TargetParsingPath') if desktop_item else None
                    if not isinstance(app_name, str) or not app_name or len(app_name) > 256 or not apps_folder:
                        continue
                    app_item = apps_folder.ParseName(app_name)
                    if not app_item or app_item.IsFolder or app_item.ExtendedProperty('System.AppUserModel.ID') != app_name:
                        continue
                name = os.path.splitext(entry.name)[0][:160]
                if not name:
                    continue
                app_id = hashlib.sha256((path.casefold() + '\\n' + digest).encode('utf-8')).hexdigest()
                shortcuts.append({'id': app_id, 'name': name, 'icon_id': app_id, '_path': path, '_digest': digest})
                paths.add(path.casefold())
                if len(shortcuts) >= 100:
                    return shortcuts
            except (OSError, pythoncom.com_error, ValueError):
                continue
    return shortcuts


def launch_desktop_shortcut(app_id, shortcuts):
    """Запустить только ярлык из последнего списка после проверки содержимого."""
    shortcut = next((item for item in shortcuts if item['id'] == app_id), None)
    if shortcut is None:
        return 'Приложение отсутствует в последнем списке'
    try:
        path = shortcut['_path']
        if os.path.islink(path) or os.path.getsize(path) > 1024 * 1024:
            return 'Ярлык изменился или недоступен'
        with open(path, 'rb') as file:
            current_digest = hashlib.sha256(file.read(1024 * 1024 + 1)).hexdigest()
        if not hmac.compare_digest(current_digest, shortcut['_digest']):
            return 'Ярлык изменился - выберите приложение заново'
        os.startfile(path)
        return f"Запрос на запуск «{shortcut['name']}» отправлен Windows"
    except OSError as error:
        return f'Не удалось запустить приложение: {error}'


def process_executable(pid):
    """Получить путь программы по PID, если Windows разрешает доступ."""
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return ''
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buffer))
        return buffer.value if kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)) else ''
    finally:
        kernel.CloseHandle(handle)


def application_icon(path):
    """Получить иконку файла как небольшой PNG; при ошибке вернуть None."""
    if not path:
        return None
    class SHFILEINFO(ctypes.Structure):
        _fields_ = [('hIcon', wintypes.HICON), ('iIcon', ctypes.c_int), ('dwAttributes', wintypes.DWORD),
                    ('szDisplayName', wintypes.WCHAR * 260), ('szTypeName', wintypes.WCHAR * 80)]
    shell = ctypes.WinDLL('shell32', use_last_error=True)
    shell.SHGetFileInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(SHFILEINFO), wintypes.UINT, wintypes.UINT]
    shell.SHGetFileInfoW.restype = ctypes.c_size_t
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon.restype = wintypes.BOOL
    info = SHFILEINFO()
    # Запрашиваем большую иконку: маленькую Windows пришлось бы растягивать.
    if not shell.SHGetFileInfoW(path, 0, ctypes.byref(info), ctypes.sizeof(info), 0x100) or not info.hIcon:
        return None
    dc = mem = bitmap = None
    screen_dc = None
    previous = None
    try:
        screen_dc = win32gui.GetDC(0)
        dc = win32ui.CreateDCFromHandle(screen_dc)
        mem = dc.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(dc, 32, 32)
        previous = mem.SelectObject(bitmap)
        # Два фона позволяют восстановить прозрачность даже у старых значков Windows.
        layers = []
        for background in (0x000000, 0xFFFFFF):
            mem.FillSolidRect((0, 0, 32, 32), background)
            win32gui.DrawIconEx(mem.GetSafeHdc(), 0, 0, info.hIcon, 32, 32, 0, None, win32con.DI_NORMAL)
            bits = bitmap.GetBitmapBits(True)
            layers.append(Image.frombytes('RGB', (32, 32), bits, 'raw', 'BGRX', 0, 1))
        pixels = []
        for black, white in zip(layers[0].getdata(), layers[1].getdata()):
            alpha = max(0, min(255, 255 - sum(w - b for b, w in zip(black, white)) // 3))
            rgb = tuple(min(255, round(channel * 255 / alpha)) for channel in black) if alpha else (0, 0, 0)
            pixels.append((*rgb, alpha))
        image = Image.new('RGBA', (32, 32))
        image.putdata(pixels)
        output = io.BytesIO()
        image.save(output, format='PNG')
        return base64.b64encode(output.getvalue()).decode('ascii')
    except Exception as error:
        print('Не удалось получить значок:', error)
        return None
    finally:
        if mem and previous:
            mem.SelectObject(previous)
        if bitmap:
            win32gui.DeleteObject(bitmap.GetHandle())
        if mem:
            mem.DeleteDC()
        if screen_dc:
            win32gui.ReleaseDC(0, screen_dc)
        user32.DestroyIcon(info.hIcon)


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


def authenticate_teacher(connection, incoming, access_code):
    challenge_bytes = incoming.readline(66)
    if len(challenge_bytes) != 65 or not challenge_bytes.endswith(b"\n"):
        raise ValueError("Получена неверная строка проверки")
    challenge = challenge_bytes[:-1].decode("ascii")
    student_proof = create_proof(access_code, "student:" + challenge)
    connection.sendall((student_proof + "\n").encode("ascii"))
    teacher_proof_bytes = incoming.readline(66)
    expected_proof = create_proof(access_code, "teacher:" + challenge)
    expected_bytes = (expected_proof + "\n").encode("ascii")

    if not hmac.compare_digest(teacher_proof_bytes, expected_bytes):
        raise ValueError("Не удалось подтвердить код доступа")


def show_open_windows():
    # Собираем данные видимых окон Windows.

    windows = []
    # Создаём пустой список для словарей с данными окон.

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    # Получаем доступ к функциям Windows для работы с окнами.

    excluded_titles = {
        "компьютер ученика",
        "program manager",
        "интерфейс ввода windows",
        "windows input experience"
    }
    # Эти заголовки пока исключаем из списка по точному совпадению.

    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    # IsWindowVisible принимает идентификатор окна.

    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    dwm = ctypes.WinDLL('dwmapi')
    dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    dwm.DwmGetWindowAttribute.restype = ctypes.c_long
    # Функция возвращает значение «истина» или «ложь».

    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    # Функция длины заголовка принимает идентификатор окна.

    user32.GetWindowTextLengthW.restype = ctypes.c_int
    # Она возвращает целое число — длину заголовка.

    user32.GetWindowTextW.argtypes = [
        wintypes.HWND,
        wintypes.LPWSTR,
        ctypes.c_int
    ]
    # GetWindowTextW принимает окно, буфер текста и размер буфера.

    user32.GetWindowTextW.restype = ctypes.c_int
    # Возвращает число скопированных символов.

    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD)
    ]
    # Функция принимает окно и адрес переменной для номера процесса.

    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    # Возвращает номер потока, создавшего окно, или 0 при ошибке.

    callback_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HWND,
        wintypes.LPARAM
    )
    # Описываем тип функции, которую Windows вызовет для каждого окна.

    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    # EnumWindows принимает обработчик окон и дополнительные данные.

    user32.EnumWindows.restype = wintypes.BOOL
    # EnumWindows возвращает значение успеха или ошибки.

    def process_window(hwnd, extra_data):
        # Эта вложенная функция обрабатывает одно окно.

        if not user32.IsWindowVisible(hwnd):
            # Если окно не считается видимым...

            return True
            # ...пропускаем его и продолжаем перебор.

        style = user32.GetWindowLongW(hwnd, -20)
        if style & 0x80 or (user32.GetWindow(hwnd, 4) and not style & 0x40000):
            return True
        cloaked = wintypes.DWORD()
        if dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0 and cloaked.value:
            return True
        title_length = user32.GetWindowTextLengthW(hwnd)
        # Узнаём длину заголовка окна.

        if title_length <= 0:
            # Если заголовок пустой...

            return True
            # ...пропускаем окно.

        title_buffer = ctypes.create_unicode_buffer(title_length + 1)
        # Создаём буфер для заголовка и завершающего нулевого символа.

        user32.GetWindowTextW(hwnd, title_buffer, title_length + 1)
        # Просим Windows записать заголовок в буфер.

        title = title_buffer.value
        # Получаем строку заголовка из буфера.

        if title.strip().casefold() in excluded_titles:
            # Если заголовок находится в наборе исключений...

            return True
            # ...пропускаем это окно.

        process_id = wintypes.DWORD()
        # Создаём переменную, в которую Windows запишет номер процесса.

        thread_id = user32.GetWindowThreadProcessId(
            hwnd,
            ctypes.byref(process_id)
        )
        # Получаем номер процесса окна.
        # byref передаёт адрес переменной process_id.

        if thread_id == 0:
            # Если Windows не смогла получить информацию об окне...

            return True
            # ...пропускаем окно.

        if process_id.value == os.getpid():
            # Если окно принадлежит самой программе ученика...

            return True
            # ...не добавляем его в список доступных окон.

        path = process_executable(process_id.value)
        exe = os.path.basename(path).casefold() if path else ''
        if exe in {'shellexperiencehost.exe', 'startmenuexperiencehost.exe', 'searchhost.exe', 'textinputhost.exe', 'nvidia overlay.exe'}:
            return True
        window_data = {
            "title": title,
            "handle": int(hwnd),
            "pid": process_id.value,
            "exe": exe,
            "icon_id": hashlib.sha256(path.casefold().encode('utf-8')).hexdigest() if path else '',
            "_path": path
        }
        # Создаём словарь с заголовком, идентификатором окна и процесса.

        windows.append(window_data)
        # Добавляем словарь в итоговый список.

        return True
        # Сообщаем Windows, что перебор нужно продолжить.

    callback = callback_type(process_window)
    # Подготавливаем обработчик в формате, который ожидает Windows.

    result = user32.EnumWindows(callback, 0)
    # Запускаем перебор окон; 0 — неиспользуемые дополнительные данные.

    if not result:
        # Если сам перебор окон завершился ошибкой...

        raise ctypes.WinError(ctypes.get_last_error())
        # ...создаём исключение с информацией об ошибке Windows.

    return windows
    # Возвращаем полный список словарей с данными окон.


def print_open_windows():
    """Вывести в консоль пример JSON с именем компьютера и окнами."""
    titles = show_open_windows()

    data = {
        "computer_user": socket.gethostname(),
        "windows":titles
    }

    json_text = json.dumps(data, ensure_ascii=False)

    print("Данные в формате JSON: ")
    print(json_text)


def request_window_close(window_handle, expected_pid):
    # window_handle — идентификатор окна Windows.
    # expected_pid — идентификатор процесса, которому окно должно принадлежать.

    if type(window_handle) is not int or not 0 < window_handle < 2 ** (ctypes.sizeof(ctypes.c_void_p) * 8):
        # Отклоняем неверный идентификатор и ноль.
        # Ноль нельзя использовать как обычный идентификатор целевого окна.

        return "Неверный идентификатор окна"

    if window_handle == 0xFFFF:
        # В Windows 0xFFFF имеет специальное значение широковещательной отправки.
        # Нам нельзя отправлять запрос всем окнам.

        return "Недопустимый идентификатор окна"

    if type(expected_pid) is not int or not 0 < expected_pid <= 0xFFFFFFFF:
        # Проверяем, что идентификатор процесса — положительное целое число.

        return "Неверный идентификатор процесса"

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    # Получаем доступ к функциям Windows для работы с окнами.

    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD)
    ]
    # Описываем типы аргументов функции Windows:
    # идентификатор окна и указатель на переменную для номера процесса.

    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    # Указываем, какой тип результата возвращает функция Windows.

    user32.PostMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM
    ]
    # Описываем типы аргументов функции отправки сообщения.

    user32.PostMessageW.restype = wintypes.BOOL
    # PostMessageW возвращает значение успеха или ошибки.

    process_id = wintypes.DWORD()
    # Создаём переменную Windows, куда будет записан номер процесса.

    thread_id = user32.GetWindowThreadProcessId(
        window_handle,
        ctypes.byref(process_id)
    )
    # Запрашиваем у Windows процесс, которому принадлежит окно.
    # byref(process_id) передаёт адрес переменной для результата.

    if thread_id == 0:
        # Windows не смогла получить данные об этом окне.

        return "Окно не найдено или уже закрыто"

    if process_id.value != expected_pid:
        # Окно теперь принадлежит не тому процессу, который мы ожидали.

        return "Окно изменилось: запрос отменён"

    if process_id.value == os.getpid():
        # Не позволяем программе ученика закрыть собственное окно.

        return "Нельзя закрыть программу ученика"

    wm_close = 0x0010
    # Числовой код сообщения Windows WM_CLOSE.

    sent = user32.PostMessageW(window_handle, wm_close, 0, 0)
    # Просим Windows поместить сообщение закрытия в очередь окна.
    # Последние два параметра для WM_CLOSE не используются, поэтому передаём 0.

    if not sent:
        # Если Windows не приняла запрос...

        error_code = ctypes.get_last_error()
        # ...получаем код последней ошибки Windows.

        return f"Не удалось отправить запрос. Код Windows: {error_code}"

    return "Запрос на закрытие отправлен"
    # Это подтверждает отправку запроса, а не фактическое закрытие окна.




def try_connection(ip_address, access_code):
    """Подключиться к преподавателю и отправлять списки окон до ошибки связи.

    ip_address — адрес сервера; результаты передаются в интерфейс через очередь.
    """
    global verified_access_code
    pythoncom.CoInitialize()
    try:
        public_file = Path(__file__).with_name("teacher-public.pem")
        if not public_file.is_file():
            raise ValueError("Рядом с student.py нужен teacher-public.pem из комплекта преподавателя.")
        trusted_cert = ssl.PEM_cert_to_DER_cert(public_file.read_text(encoding="ascii"))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE  # Проверяем сертификат по локальной публичной копии до передачи кода.
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        with socket.create_connection((ip_address, SERVER_PORT), timeout=10) as raw_connection, context.wrap_socket(raw_connection, server_hostname=ip_address) as connection:
            if not hmac.compare_digest(connection.getpeercert(binary_form=True), trusted_cert):
                raise ValueError("Сертификат преподавателя отличается. Проверьте адрес и комплект класса.")
            with connection.makefile("rb") as incoming:
                authenticate_teacher(connection, incoming, access_code)
                verified_access_code = access_code.encode("utf-8")
                try:
                    save_connection(ip_address, access_code)
                except (pywintypes.error, ValueError, TypeError):
                    saved = False
                else:
                    saved = True
                connection_results.put(('connected', (ip_address, access_code, saved)))
                close_result = None
                icon_cache = {}
                sent_icons = set()
                desktop_apps = []
                next_desktop_scan = 0
                while True:
                    computer_name = socket.gethostname()
                    window_titles = show_open_windows()
                    if time.monotonic() >= next_desktop_scan:
                        desktop_apps = desktop_shortcuts()
                        next_desktop_scan = time.monotonic() + 15
                    icons = {}
                    for item in window_titles + desktop_apps:
                        path = item.get('_path', '')
                        icon_id = item['icon_id']
                        if not icon_id or icon_id in sent_icons or len(icons) >= 2:
                            continue
                        if icon_id not in icon_cache:
                            icon_cache[icon_id] = application_icon(path)
                        if icon_cache.get(icon_id):
                            icons[icon_id] = icon_cache[icon_id]
                            sent_icons.add(icon_id)

                    data = {
                        "computer_name": computer_name,
                        "windows": [{key: value for key, value in window.items() if not key.startswith('_')} for window in window_titles],
                        "desktop_apps": [{key: item[key] for key in ('id', 'name', 'icon_id')} for item in desktop_apps],
                        "icons": icons
                    }
                    if close_result is not None:
                        data["close_result"] = close_result
                        close_result = None

                    json_text = json.dumps(data, ensure_ascii=False)
                    message = json_text + "\n"

                    connection.sendall(message.encode("utf-8"))

                    reply_bytes = incoming.readline(65537)

                    if len(reply_bytes) > 65536 or not reply_bytes.endswith(b"\n"):
                        raise ConnectionError("Ответ не получен полностью")

                    reply = json.loads(reply_bytes.decode("utf-8"))
                    if not isinstance(reply, dict):
                        raise ValueError("Неверный формат команды")
                    action = reply.get("action")
                    if action == "close":
                        target = {"handle": reply.get("handle"), "pid": reply.get("pid"),
                                  "title": reply.get("title")}
                        if not any(all(window.get(key) == value for key, value in target.items()) for window in window_titles):
                            close_result = "Окно изменилось или отсутствует в последнем списке"
                        else:
                            close_result = request_window_close(target["handle"], target["pid"])
                        print("Результат запроса:", close_result)
                    elif action == 'launch':
                        app_id = reply.get('id')
                        if not isinstance(app_id, str) or len(app_id) != 64:
                            close_result = 'Некорректный идентификатор приложения'
                        else:
                            close_result = launch_desktop_shortcut(app_id, desktop_apps)
                        connection_results.put(('notice', close_result))
                        print('Результат запуска:', close_result)
                    elif action != "wait":
                        raise ValueError("Неизвестная команда преподавателя")

                    time.sleep(3)

    except OSError as error:
        connection_results.put(("disconnected", f"Соединение завершено: {error}"))

    except UnicodeDecodeError:
        connection_results.put(("connection_error", "Не удалось прочитать ответ"))

    except ValueError as error:
        connection_results.put(("connection_error", str(error)))
    finally:
        pythoncom.CoUninitialize()

def check_connection_result():
    """Показать событие соединения из очереди и запланировать следующую проверку."""
    global retry_credentials, retry_timer, connecting
    try:
        event_type, message = connection_results.get_nowait()
    except queue.Empty:
        pass
    else:
        if event_type == 'connected':
            address, code, saved = message
            retry_credentials = (address, code)
            status_label.configure(text='Подключено к преподавателю', text_color='#17685d')
            recovery_label.configure(text='Данные сохранены в Windows. Следующий запуск подключится автоматически.'
                                     if saved else 'Windows не сохранила данные. После перезапуска введите их заново.')
        else:
            status_label.configure(text=message, text_color='#514062')
        if event_type in ('disconnected', 'connection_error'):
            connecting = False
            connect_button.configure(state="normal")
            ip_entry.configure(state='normal')
            code_entry.configure(state='normal')
            if event_type == 'disconnected' and retry_credentials and retry_timer is None:
                status_label.configure(text=f"{message}\nПовтор через 10 секунд")
                retry_timer = app.after(10000, retry_connection)

    app.after(100, check_connection_result)


def connect_to_teacher(automatic=False):
    """Проверить введённые данные и запустить подключение в фоновом потоке."""
    global retry_timer, retry_credentials, connecting
    if connecting:
        return
    if retry_timer is not None:
        app.after_cancel(retry_timer)
        retry_timer = None
    ip_address = ip_entry.get().strip()
    access_code = code_entry.get()
    if retry_credentials and (ip_address, access_code) != retry_credentials:
        retry_credentials = None

    if ip_address == "":
        status_label.configure(text="Введите IP-адрес преподавателя")
    elif access_code == "":
        status_label.configure(text="Введите код доступа")
    elif len(access_code) < 12:
        status_label.configure(text="Код должен содержать не менее 12 символов")
    else:
        connecting = True
        status_label.configure(text="Подключаемся автоматически…" if automatic else "Подключение…",
                               text_color='#514062')
        connect_button.configure(state="disabled")
        ip_entry.configure(state='disabled')
        code_entry.configure(state='disabled')

        connection_thread= threading.Thread(
            target=try_connection,
            args=(ip_address, access_code),
            daemon = True
        )

        connection_thread.start()


def retry_connection():
    global retry_timer
    retry_timer = None
    if retry_credentials == (ip_entry.get().strip(), code_entry.get()):
        connect_to_teacher(automatic=True)
    elif retry_credentials:
        status_label.configure(text='Данные изменились. Нажмите «Подключиться».')


def restore_connection():
    global retry_credentials, verified_access_code
    retry_credentials = load_connection()
    if retry_credentials:
        verified_access_code = retry_credentials[1].encode('utf-8')
        ip_entry.insert(0, retry_credentials[0])
        code_entry.insert(0, retry_credentials[1])
        recovery_label.configure(text='Используем адрес и код последнего успешного подключения.')
        retry_connection()


def request_exit():
    """Проверить последний подтверждённый преподавателем код перед закрытием."""
    if verified_access_code is None:
        messagebox.showinfo("Закрытие программы", "Сначала подключитесь к преподавателю, чтобы подтвердить код доступа.")
        return
    entered = simpledialog.askstring("Закрытие программы", "Введите код преподавателя:", show="*", parent=app)
    if entered is None:
        return
    if hmac.compare_digest(entered.encode("utf-8"), verified_access_code):
        if tray_icon:
            tray_icon.stop()
        app.destroy()
    else:
        messagebox.showerror("Закрытие программы", "Неверный код доступа.", parent=app)


app = ctk.CTk()
app.iconbitmap(str(student_icon_path()))
app.title("Класс — компьютер ученика")
app.geometry("490x560")
app.minsize(460, 545)
app.configure(fg_color="#f5f2fb")
app.protocol("WM_DELETE_WINDOW", request_exit)
app.bind('<Unmap>', minimize_to_tray)

content = ctk.CTkFrame(app, fg_color="transparent")
content.pack(fill="both", expand=True, padx=24, pady=20)
ctk.CTkLabel(content, text="Компьютер ученика", anchor="w", text_color="#302243",
             font=ctk.CTkFont(family="Segoe UI", size=23, weight="bold")).pack(fill="x")
ctk.CTkLabel(content, text="Подключение к преподавателю", anchor="w", text_color="#756a84",
             font=ctk.CTkFont(family="Segoe UI", size=13)).pack(fill="x", pady=(0, 12))

status_card = ctk.CTkFrame(content, fg_color="#f0eafa", corner_radius=12, border_width=1, border_color="#dfd2ef")
status_card.pack(fill="x", pady=(0, 12))
ctk.CTkLabel(status_card, text="СОСТОЯНИЕ СОЕДИНЕНИЯ", text_color="#716183", anchor="w",
             font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold")).pack(fill="x", padx=16, pady=(9, 0))
status_label = ctk.CTkLabel(status_card, text="Нет подключения", anchor="w", text_color="#47345f",
                            wraplength=380, justify="left", font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"))
status_label.pack(fill="x", padx=16, pady=(0, 9))
recovery_label = ctk.CTkLabel(status_card, text="После первого подключения Windows запомнит адрес и код.",
                              text_color="#675d79", anchor="w", wraplength=370, justify="left", height=20)
recovery_label.pack(fill="x", padx=16, pady=(0, 10))

card = ctk.CTkFrame(content, fg_color="#ffffff", corner_radius=12, border_width=1, border_color="#e2d9ef")
card.pack(fill="x")
ctk.CTkLabel(card, text="Адрес преподавателя", text_color="#493957", anchor="w").pack(fill="x", padx=16, pady=(10, 1))
ip_entry = ctk.CTkEntry(card, placeholder_text="Например, 192.168.1.10", height=34,
                        fg_color="#faf8fd", border_color="#ded5eb", text_color="#302243", placeholder_text_color="#91849e")
ip_entry.pack(fill="x", padx=16)
ctk.CTkLabel(card, text="Общий код доступа", text_color="#493957", anchor="w").pack(fill="x", padx=16, pady=(6, 1))
code_entry = ctk.CTkEntry(card, placeholder_text="Код преподавателя", show="*", height=34,
                          fg_color="#faf8fd", border_color="#ded5eb", text_color="#302243", placeholder_text_color="#91849e")
code_entry.pack(fill="x", padx=16)
connect_button = ctk.CTkButton(card, text="Подключиться", command=connect_to_teacher, height=36,
                               fg_color="#67439a", hover_color="#513479", text_color="#ffffff", text_color_disabled="#dcd0ea")
connect_button.pack(fill="x", padx=16, pady=(12, 14))

ctk.CTkLabel(content, text="Что видит преподаватель", anchor="w", text_color="#493957",
             font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold")).pack(fill="x", pady=(10, 0))
ctk.CTkLabel(content, text="Преподаватель видит открытые окна и ярлыки рабочего стола. Он может запросить запуск приложения или закрытие окна.",
             text_color="#756a84", anchor="nw", wraplength=390, justify="left",
             font=ctk.CTkFont(family="Segoe UI", size=12)).pack(fill="x")

app.after(100, check_connection_result)
app.after_idle(restore_connection)
app.after(100, check_tray_events)
start_tray()
app.mainloop()
