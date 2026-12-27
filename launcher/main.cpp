// Clip Desk's window: starts the engine that ships in runtime\, shows it, and closes it again.
#define WINVER 0x0A00
#define _WIN32_WINNT 0x0A00
#include <winsock2.h>
#include <windows.h>
#include <windowsx.h>
#include <shellapi.h>
#include <shobjidl.h>
#include <shlobj.h>
#include <dwmapi.h>
#include <algorithm>
#include <string>
#include "WebView2.h"

using std::wstring;
static const wchar_t *CLASS = L"ClipDeskWindow";
static const COLORREF DARK = RGB(0x1e, 0x1e, 0x20);
static const UINT WM_READY = WM_APP + 1, WM_FAILED = WM_APP + 2;
static HWND win;
static HANDLE job, server;
static int port;
static wstring folder, data, startAt;               // the program, its data, and where a folder picker opens
static bool installed;
static ICoreWebView2Controller *control;
static ICoreWebView2 *page;
static bool loaded, inBrowser;
static ULONGLONG askedToClose;

static int scaled(int v) { return MulDiv(v, GetDpiForWindow(win), 96); }
static bool exists(const wstring &p) { return GetFileAttributesW(p.c_str()) != INVALID_FILE_ATTRIBUTES; }
static void say(const wchar_t *t) { MessageBoxW(win, t, L"Clip Desk", MB_OK | MB_ICONWARNING); }
static wstring address() { return L"http://127.0.0.1:" + std::to_wstring(port); }

// one small class for every WebView2 callback
template <class I, class F, class... A> struct Handler : I {
    LONG refs = 1; F f; const IID &id;
    Handler(const IID &i, F fn) : f(fn), id(i) {}
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID r, void **o) override {
        if (r == IID_IUnknown || r == id) { *o = this; AddRef(); return S_OK; }
        *o = nullptr; return E_NOINTERFACE;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return InterlockedIncrement(&refs); }
    ULONG STDMETHODCALLTYPE Release() override { LONG n = InterlockedDecrement(&refs); if (!n) delete this; return n; }
    HRESULT STDMETHODCALLTYPE Invoke(A... a) override { return f(a...); }
};
#define ON(NAME, A1, A2, ...) ([&] { auto fn = __VA_ARGS__; return new Handler<NAME, decltype(fn), A1, A2>(IID_##NAME, fn); }())

static wstring quoted(const wstring &s) {
    wstring o = L"\"";
    for (wchar_t c : s) {
        if (c == L'"' || c == L'\\') { o += L'\\'; o += c; }
        else if (c < 32) o += L' ';
        else o += c;
    }
    return o + L"\"";
}
static void tell(const wstring &json) { if (page) page->PostWebMessageAsJson(json.c_str()); }

static void place() {
    if (!control) return;
    RECT r; GetClientRect(win, &r);
    if (!IsZoomed(win)) r.top += scaled(4);       // a strip the mouse can grab to resize from the top
    control->put_Bounds(r);
}

enum { VIDEO, CLIPS_FOLDER, SAVE, OLD };
static wstring choose(int what) {
    bool dir = what != VIDEO;
    wstring out; IFileOpenDialog *d = nullptr;
    if (FAILED(CoCreateInstance(CLSID_FileOpenDialog, nullptr, CLSCTX_INPROC_SERVER, IID_IFileOpenDialog, (void **)&d))) return out;
    DWORD o; d->GetOptions(&o);
    d->SetOptions(o | FOS_FORCEFILESYSTEM | (dir ? FOS_PICKFOLDERS : FOS_FILEMUSTEXIST));
    if (!dir) {
        COMDLG_FILTERSPEC f[] = {{L"Videos", L"*.mp4;*.mov;*.mkv;*.webm;*.avi;*.m4v;*.mts;*.ts;*.wmv;*.flv;*.mpg;*.mpeg"}, {L"All files", L"*.*"}};
        d->SetFileTypes(2, f);
    }
    static const wchar_t *titles[] = {L"Choose a video", L"Choose your clips folder", L"Choose where to save", L"Choose your old Clip Desk folder"};
    d->SetTitle(titles[what]);
    IShellItem *at = nullptr;
    if (what == SAVE) d->SetOkButtonLabel(L"Save here");
    if (what == SAVE && SUCCEEDED(SHCreateItemFromParsingName(startAt.c_str(), nullptr, IID_IShellItem, (void **)&at))) { d->SetFolder(at); at->Release(); }
    IShellItem *it = nullptr;
    if (SUCCEEDED(d->Show(win)) && SUCCEEDED(d->GetResult(&it))) {
        PWSTR p = nullptr;
        if (SUCCEEDED(it->GetDisplayName(SIGDN_FILESYSPATH, &p))) { out = p; CoTaskMemFree(p); }
        it->Release();
    }
    d->Release();
    return out;
}

static void message(const wstring &m) {            // sent by the title bar and menus in the page
    if (m == L"min") ShowWindow(win, SW_MINIMIZE);
    else if (m == L"max") ShowWindow(win, IsZoomed(win) ? SW_RESTORE : SW_MAXIMIZE);
    else if (m == L"close") DestroyWindow(win);
    else if (m == L"pin:1" || m == L"pin:0")
        SetWindowPos(win, m == L"pin:1" ? HWND_TOPMOST : HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE);
    else if (m == L"video" || m == L"folder") PostMessageW(win, WM_APP + 3, m == L"folder" ? CLIPS_FOLDER : VIDEO, 0);
    else if (!m.compare(0, 5, L"save:")) { startAt = m.substr(5); PostMessageW(win, WM_APP + 3, SAVE, 0); }
    else if (!m.compare(0, 4, L"old:")) PostMessageW(win, WM_APP + 3, OLD, 0);
    else if (m == L"hello") { loaded = true; tell(IsZoomed(win) ? L"{\"max\":true}" : L"{\"max\":false}"); }
}

static void openInBrowser(HRESULT why) {           // no WebView2 on this PC: the app still works
    HANDLE f = CreateFileW((data + L"\\window-error.txt").c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, 0, nullptr);
    if (f != INVALID_HANDLE_VALUE) { char t[64]; DWORD n = wsprintfA(t, "WebView2 error 0x%08X", (unsigned)why); WriteFile(f, t, n, &n, nullptr); CloseHandle(f); }
    inBrowser = true;
    ShellExecuteW(win, L"open", address().c_str(), nullptr, nullptr, SW_SHOWNORMAL);
    InvalidateRect(win, nullptr, TRUE);
}

static bool web(PCWSTR u) { return !wcsncmp(u, L"https://", 8) || !wcsncmp(u, L"http://", 7); }

static void created(ICoreWebView2Controller *c) {
    control = c; c->AddRef();
    c->get_CoreWebView2(&page);
    ICoreWebView2Controller2 *c2 = nullptr;
    if (SUCCEEDED(c->QueryInterface(IID_ICoreWebView2Controller2, (void **)&c2))) {
        c2->put_DefaultBackgroundColor({255, 0x1e, 0x1e, 0x20}); c2->Release();
    }
    ICoreWebView2Settings *s = nullptr; page->get_Settings(&s);
    s->put_AreDevToolsEnabled(FALSE); s->put_IsStatusBarEnabled(FALSE); s->put_IsZoomControlEnabled(FALSE);
    ICoreWebView2Settings3 *s3 = nullptr;
    if (SUCCEEDED(s->QueryInterface(IID_ICoreWebView2Settings3, (void **)&s3))) { s3->put_AreBrowserAcceleratorKeysEnabled(FALSE); s3->Release(); }
    ICoreWebView2Settings9 *s9 = nullptr;          // lets the page's title bar move the window
    if (SUCCEEDED(s->QueryInterface(IID_ICoreWebView2Settings9, (void **)&s9))) { s9->put_IsNonClientRegionSupportEnabled(TRUE); s9->Release(); }
    s->Release();
    EventRegistrationToken t;
    page->add_WebMessageReceived(ON(ICoreWebView2WebMessageReceivedEventHandler, ICoreWebView2 *, ICoreWebView2WebMessageReceivedEventArgs *,
        [](ICoreWebView2 *, ICoreWebView2WebMessageReceivedEventArgs *a) -> HRESULT {
            PWSTR from = nullptr, m = nullptr;
            bool ours = SUCCEEDED(a->get_Source(&from)) && !wcsncmp(from, (address() + L"/").c_str(), address().size() + 1);
            if (ours && SUCCEEDED(a->TryGetWebMessageAsString(&m))) message(m);
            CoTaskMemFree(from); CoTaskMemFree(m); return S_OK; }), &t);
    page->add_NavigationStarting(ON(ICoreWebView2NavigationStartingEventHandler, ICoreWebView2 *, ICoreWebView2NavigationStartingEventArgs *,
        [](ICoreWebView2 *, ICoreWebView2NavigationStartingEventArgs *a) -> HRESULT {
            PWSTR u = nullptr; a->get_Uri(&u);
            if (wcsncmp(u, (address() + L"/").c_str(), address().size() + 1)) a->put_Cancel(TRUE);
            CoTaskMemFree(u); return S_OK; }), &t);
    page->add_NewWindowRequested(ON(ICoreWebView2NewWindowRequestedEventHandler, ICoreWebView2 *, ICoreWebView2NewWindowRequestedEventArgs *,
        [](ICoreWebView2 *, ICoreWebView2NewWindowRequestedEventArgs *a) -> HRESULT {
            PWSTR u = nullptr; a->get_Uri(&u); a->put_Handled(TRUE);
            if (web(u)) ShellExecuteW(win, L"open", u, nullptr, nullptr, SW_SHOWNORMAL);
            CoTaskMemFree(u); return S_OK; }), &t);
    page->add_PermissionRequested(ON(ICoreWebView2PermissionRequestedEventHandler, ICoreWebView2 *, ICoreWebView2PermissionRequestedEventArgs *,
        [](ICoreWebView2 *, ICoreWebView2PermissionRequestedEventArgs *a) -> HRESULT {
            COREWEBVIEW2_PERMISSION_KIND k; a->get_PermissionKind(&k);     // only for Edit > Paste as heading
            a->put_State(k == COREWEBVIEW2_PERMISSION_KIND_CLIPBOARD_READ ? COREWEBVIEW2_PERMISSION_STATE_ALLOW : COREWEBVIEW2_PERMISSION_STATE_DENY);
            return S_OK; }), &t);
    page->add_ProcessFailed(ON(ICoreWebView2ProcessFailedEventHandler, ICoreWebView2 *, ICoreWebView2ProcessFailedEventArgs *,
        [](ICoreWebView2 *p, ICoreWebView2ProcessFailedEventArgs *a) -> HRESULT {
            COREWEBVIEW2_PROCESS_FAILED_KIND k; a->get_ProcessFailedKind(&k);
            if (k == COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_EXITED) p->Reload();
            return S_OK; }), &t);
    place();
    page->Navigate((address() + L"/").c_str());
    c->MoveFocus(COREWEBVIEW2_MOVE_FOCUS_REASON_PROGRAMMATIC);
}

static void openPage() {
    SetTimer(win, 1, 40000, nullptr);              // if the page never appears, use the browser instead
    typedef HRESULT(STDAPICALLTYPE * Create)(PCWSTR, PCWSTR, ICoreWebView2EnvironmentOptions *, ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *);
    HMODULE dll = LoadLibraryW((folder + L"\\runtime\\WebView2Loader.dll").c_str());
    Create create = dll ? (Create)(void *)GetProcAddress(dll, "CreateCoreWebView2EnvironmentWithOptions") : nullptr;
    if (!create) return openInBrowser(HRESULT_FROM_WIN32(GetLastError()));
    HRESULT hr = create(nullptr, (data + L"\\window").c_str(), nullptr,
        ON(ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler, HRESULT, ICoreWebView2Environment *,
        [](HRESULT e, ICoreWebView2Environment *env) -> HRESULT {
            if (FAILED(e) || !env) { openInBrowser(e); return S_OK; }
            env->CreateCoreWebView2Controller(win, ON(ICoreWebView2CreateCoreWebView2ControllerCompletedHandler, HRESULT, ICoreWebView2Controller *,
                [](HRESULT e2, ICoreWebView2Controller *c) -> HRESULT {
                    if (FAILED(e2) || !c) openInBrowser(e2); else created(c);
                    return S_OK; }));
            return S_OK; }));
    if (FAILED(hr)) openInBrowser(hr);
}

static int freePort() {
    for (int want : {8765, 0}) {
        SOCKET s = socket(AF_INET, SOCK_STREAM, 0);
        sockaddr_in a = {}; a.sin_family = AF_INET; a.sin_addr.s_addr = htonl(INADDR_LOOPBACK); a.sin_port = htons(want);
        BOOL only = TRUE; setsockopt(s, SOL_SOCKET, SO_EXCLUSIVEADDRUSE, (char *)&only, sizeof only);
        int n = sizeof a, ok = !bind(s, (sockaddr *)&a, n) && !getsockname(s, (sockaddr *)&a, &n);
        closesocket(s);
        if (ok) return ntohs(a.sin_port);
    }
    return 8766;
}

static bool startServer() {
    SECURITY_ATTRIBUTES sa = {sizeof sa, nullptr, TRUE};
    HANDLE log = CreateFileW((data + L"\\log.txt").c_str(), GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_DELETE, &sa, CREATE_ALWAYS, 0, nullptr);
    HANDLE nul = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, nullptr);
    SetEnvironmentVariableW(L"CLIPDESK_PORT", std::to_wstring(port).c_str());
    SetEnvironmentVariableW(L"CLIPDESK_NO_BROWSER", L"1");
    SetEnvironmentVariableW(L"CLIPDESK_DATA", data.c_str());
    SetEnvironmentVariableW(L"PYTHONUTF8", L"1");
    SetEnvironmentVariableW(L"PYTHONUNBUFFERED", L"1");
    job = CreateJobObjectW(nullptr, nullptr);      // when this program ends, however it ends, its helpers do too
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION li = {};
    li.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK;
    SetInformationJobObject(job, JobObjectExtendedLimitInformation, &li, sizeof li);
    STARTUPINFOW si = {}; si.cb = sizeof si; si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = nul; si.hStdOutput = log; si.hStdError = log;
    PROCESS_INFORMATION pi = {};
    wstring cmd = L"\"" + folder + L"\\runtime\\python.exe\" " +
        (installed ? L"-X \"pycache_prefix=" + data + L"\\cache\" " : wstring()) + L"\"" + folder + L"\\app.py\"";
    bool ok = CreateProcessW(nullptr, &cmd[0], nullptr, nullptr, TRUE, CREATE_NO_WINDOW | CREATE_SUSPENDED, nullptr, folder.c_str(), &si, &pi);
    if (ok) { AssignProcessToJobObject(job, pi.hProcess); ResumeThread(pi.hThread); CloseHandle(pi.hThread); server = pi.hProcess; }
    CloseHandle(log); CloseHandle(nul);
    return ok;
}

static DWORD WINAPI waitForServer(void *) {        // the first start can be slow while Windows checks the files
    for (int i = 0; i < 1800; i++) {
        if (WaitForSingleObject(server, 100) == WAIT_OBJECT_0) break;
        SOCKET s = socket(AF_INET, SOCK_STREAM, 0);
        sockaddr_in a = {}; a.sin_family = AF_INET; a.sin_addr.s_addr = htonl(INADDR_LOOPBACK); a.sin_port = htons(port);
        bool up = !connect(s, (sockaddr *)&a, sizeof a);
        closesocket(s);
        if (up) { PostMessageW(win, WM_READY, 0, 0); return 0; }
    }
    PostMessageW(win, WM_FAILED, 0, 0);
    return 0;
}

static wstring placeFile() { return data + L"\\window.dat"; }
static void remember() {
    WINDOWPLACEMENT p = {}; p.length = sizeof p; GetWindowPlacement(win, &p);
    HANDLE f = CreateFileW(placeFile().c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, 0, nullptr);
    DWORD n; if (f != INVALID_HANDLE_VALUE) { WriteFile(f, &p, sizeof p, &n, nullptr); CloseHandle(f); }
}
static bool recall() {
    WINDOWPLACEMENT p = {}; DWORD n = 0;
    HANDLE f = CreateFileW(placeFile().c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    if (f == INVALID_HANDLE_VALUE) return false;
    ReadFile(f, &p, sizeof p, &n, nullptr); CloseHandle(f);
    if (n != sizeof p || p.length != sizeof p || !MonitorFromRect(&p.rcNormalPosition, MONITOR_DEFAULTTONULL)) return false;
    if (p.showCmd != SW_SHOWMAXIMIZED) p.showCmd = SW_SHOWNORMAL;
    return SetWindowPlacement(win, &p);
}

static LRESULT CALLBACK proc(HWND h, UINT m, WPARAM w, LPARAM l) {
    switch (m) {
    case WM_NCCALCSIZE:
        if (w) {                                   // keep Windows' resize edges, drop its title bar
            NCCALCSIZE_PARAMS *p = (NCCALCSIZE_PARAMS *)l;
            LONG top = p->rgrc[0].top;
            LRESULT r = DefWindowProcW(h, m, w, l);
            UINT d = GetDpiForWindow(h);
            p->rgrc[0].top = top + (IsZoomed(h) ? GetSystemMetricsForDpi(SM_CYSIZEFRAME, d) + GetSystemMetricsForDpi(SM_CXPADDEDBORDER, d) : 0);
            return r;
        }
        break;
    case WM_NCHITTEST: {
        LRESULT r = DefWindowProcW(h, m, w, l);
        if (r != HTCLIENT) return r;
        POINT p = {GET_X_LPARAM(l), GET_Y_LPARAM(l)}; ScreenToClient(h, &p);
        if (!IsZoomed(h) && p.y < scaled(5)) return HTTOP;
        return control ? HTCLIENT : HTCAPTION;
    }
    case WM_GETMINMAXINFO: {
        MINMAXINFO *i = (MINMAXINFO *)l; UINT d = GetDpiForWindow(h);
        i->ptMinTrackSize = {MulDiv(760, d, 96), MulDiv(520, d, 96)};
        return 0;
    }
    case WM_SIZE:
        if (w != SIZE_MINIMIZED) { place(); tell(w == SIZE_MAXIMIZED ? L"{\"max\":true}" : L"{\"max\":false}"); }
        return 0;
    case WM_MOVE: if (control) control->NotifyParentWindowPositionChanged(); return 0;
    case WM_DPICHANGED: {
        RECT *r = (RECT *)l;
        SetWindowPos(h, nullptr, r->left, r->top, r->right - r->left, r->bottom - r->top, SWP_NOZORDER | SWP_NOACTIVATE);
        return 0;
    }
    case WM_SETFOCUS: if (control) control->MoveFocus(COREWEBVIEW2_MOVE_FOCUS_REASON_PROGRAMMATIC); return 0;
    case WM_PAINT: {
        PAINTSTRUCT ps; HDC dc = BeginPaint(h, &ps);
        if (!control) {
            RECT r; GetClientRect(h, &r);
            HFONT f = CreateFontW(-scaled(17), 0, 0, 0, 400, 0, 0, 0, DEFAULT_CHARSET, 0, 0, CLEARTYPE_QUALITY, 0, L"Segoe UI");
            HGDIOBJ old = SelectObject(dc, f); SetBkMode(dc, TRANSPARENT); SetTextColor(dc, RGB(0xae, 0xae, 0xb2));
            const wchar_t *t = inBrowser ? L"Clip Desk is open in your browser. Keep this window open while you use it."
                                         : L"Starting Clip Desk. The first start can take a minute.";
            DrawTextW(dc, t, -1, &r, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
            SelectObject(dc, old); DeleteObject(f);
        }
        EndPaint(h, &ps); return 0;
    }
    case WM_READY: openPage(); return 0;
    case WM_TIMER:
        KillTimer(h, 1);
        if (!loaded && !inBrowser) {
            if (control) { control->Close(); control = nullptr; page = nullptr; }
            openInBrowser(HRESULT_FROM_WIN32(ERROR_TIMEOUT));
        }
        return 0;
    case WM_FAILED:
        say((L"Clip Desk couldn't start.\n\nClose it and try again. If it keeps happening, send Claude this file:\n" + data + L"\\log.txt").c_str());
        DestroyWindow(h); return 0;
    case WM_APP + 3: {
        wstring p = choose(w);
        tell(wstring(w == VIDEO ? L"{\"video\":" : w == CLIPS_FOLDER ? L"{\"folder\":" : L"{\"picked\":") + quoted(p) + L"}"); return 0;
    }
    case WM_CLOSE: {                               // the page asks first if a clip is still being saved
        ULONGLONG t = GetTickCount64();
        if (loaded && !inBrowser && t - askedToClose > 4000) { askedToClose = t; tell(L"{\"closing\":true}"); }
        else DestroyWindow(h);
        return 0;
    }
    case WM_DESTROY:
        remember();
        if (control) { control->Close(); control = nullptr; page = nullptr; }
        PostQuitMessage(0); return 0;
    }
    return DefWindowProcW(h, m, w, l);
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE, PWSTR, int) {
    CreateMutexW(nullptr, TRUE, L"Local\\ClipDeskApp");
    if (GetLastError() == ERROR_ALREADY_EXISTS) {
        if (HWND h = FindWindowW(CLASS, nullptr)) { if (IsIconic(h)) ShowWindow(h, SW_RESTORE); SetForegroundWindow(h); }
        return 0;
    }
    wchar_t path[32768]; GetModuleFileNameW(nullptr, path, 32768);
    folder = path; folder.resize(folder.find_last_of(L'\\'));
    if (!exists(folder + L"\\runtime\\python.exe") || !exists(folder + L"\\app.py")) {
        say(L"Some of Clip Desk's files are missing. Install it again, or unzip the whole folder if you use the zip version."); return 1;
    }
    installed = exists(folder + L"\\installed.txt");  // put there by the installer: Program Files can't hold data
    data = folder + L"\\data";
    PWSTR local = nullptr;
    if (installed && SUCCEEDED(SHGetKnownFolderPath(FOLDERID_LocalAppData, KF_FLAG_CREATE, nullptr, &local))) data = wstring(local) + L"\\Clip Desk";
    CoTaskMemFree(local);
    CreateDirectoryW(data.c_str(), nullptr);
    HANDLE probe = CreateFileW((data + L"\\log.txt").c_str(), GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_DELETE, nullptr, OPEN_ALWAYS, 0, nullptr);
    if (probe == INVALID_HANDLE_VALUE) { say(installed ? (L"Clip Desk can't save files in " + data).c_str()
                      : L"Clip Desk can't save files in this folder. Move the whole folder to Documents and open it there.");
        return 1; }
    CloseHandle(probe);
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    WSADATA wd; WSAStartup(MAKEWORD(2, 2), &wd);

    WNDCLASSEXW c = {}; c.cbSize = sizeof c; c.lpfnWndProc = proc; c.hInstance = inst; c.lpszClassName = CLASS;
    c.hCursor = LoadCursor(nullptr, IDC_ARROW); c.hbrBackground = CreateSolidBrush(DARK);
    c.hIcon = LoadIconW(inst, MAKEINTRESOURCEW(1));
    c.hIconSm = (HICON)LoadImageW(inst, MAKEINTRESOURCEW(1), IMAGE_ICON, GetSystemMetrics(SM_CXSMICON), GetSystemMetrics(SM_CYSMICON), 0);
    RegisterClassExW(&c);
    win = CreateWindowExW(0, CLASS, L"Clip Desk", WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN, CW_USEDEFAULT, CW_USEDEFAULT, 1280, 820, nullptr, nullptr, inst, nullptr);
    BOOL dark = TRUE; DwmSetWindowAttribute(win, 20, &dark, sizeof dark);
    if (!recall()) {
        RECT a; SystemParametersInfoW(SPI_GETWORKAREA, 0, &a, 0);
        int W = std::min((int)(a.right - a.left), scaled(1440)), H = std::min((int)(a.bottom - a.top), scaled(900));
        SetWindowPos(win, nullptr, a.left + (a.right - a.left - W) / 2, a.top + (a.bottom - a.top - H) / 2, W, H, SWP_NOZORDER);
        ShowWindow(win, SW_SHOWNORMAL);
    }
    SetWindowPos(win, nullptr, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED);
    UpdateWindow(win);
    port = freePort();
    if (!startServer()) { say(L"Clip Desk's engine couldn't start. Your antivirus may be holding runtime\\python.exe."); return 1; }
    CloseHandle(CreateThread(nullptr, 0, waitForServer, nullptr, 0, nullptr));
    MSG m;
    while (GetMessageW(&m, nullptr, 0, 0) > 0) { TranslateMessage(&m); DispatchMessageW(&m); }
    TerminateJobObject(job, 0);
    return 0;
}
