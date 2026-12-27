# Optional Windows companion for plsqlwks in PuTTY or cmd.exe with SSH/WSL.
# No installation or administrator rights required.
param([switch]$SelfTest)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'This helper runs on the Windows computer hosting the terminal.' }

Add-Type @'
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;

public static class PlsqlwksPuttyKeys {
    private delegate IntPtr KeyboardProc(int code, IntPtr message, IntPtr data);
    private static readonly KeyboardProc Callback = OnKey;
    private static readonly HashSet<uint> Suppressed = new HashSet<uint>();
    private static IntPtr hook, selectedWindow;
    private static uint selectedProcess;

    [StructLayout(LayoutKind.Sequential)]
    private struct Keyboard { public uint key, scan, flags, time; public UIntPtr extra; }
    [StructLayout(LayoutKind.Sequential)]
    private struct Message {
        public IntPtr window; public uint message; public UIntPtr wParam;
        public IntPtr lParam; public uint time; public int x, y; public uint reserved;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct GuiThread {
        public uint size, flags;
        public IntPtr active, focus, capture, menuOwner, moveSize, caret;
        public int left, top, right, bottom;
    }
    [DllImport("user32.dll", SetLastError=true)]
    private static extern IntPtr SetWindowsHookEx(int id, KeyboardProc callback, IntPtr module, uint thread);
    [DllImport("user32.dll")]
    private static extern bool UnhookWindowsHookEx(IntPtr handle);
    [DllImport("user32.dll")]
    private static extern IntPtr CallNextHookEx(IntPtr handle, int code, IntPtr message, IntPtr data);
    [DllImport("user32.dll")]
    private static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    private static extern int GetClassName(IntPtr window, StringBuilder name, int size);
    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    [DllImport("user32.dll")]
    private static extern bool GetGUIThreadInfo(uint thread, ref GuiThread info);
    [DllImport("user32.dll")]
    private static extern bool IsChild(IntPtr parent, IntPtr child);
    [DllImport("user32.dll", SetLastError=true)]
    private static extern bool PostMessage(IntPtr window, uint message, IntPtr wParam, IntPtr lParam);
    [DllImport("user32.dll", SetLastError=true)]
    private static extern int GetMessage(out Message message, IntPtr window, uint min, uint max);
    [DllImport("user32.dll")]
    private static extern bool TranslateMessage(ref Message message);
    [DllImport("user32.dll")]
    private static extern IntPtr DispatchMessage(ref Message message);
    [DllImport("user32.dll")]
    private static extern bool PostThreadMessage(uint thread, uint message, IntPtr wParam, IntPtr lParam);
    [DllImport("kernel32.dll")]
    private static extern uint GetCurrentThreadId();
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode)]
    private static extern IntPtr GetModuleHandle(string name);

    public static string Translate(uint key, bool ctrl, bool shift, bool alt, bool rightAlt = false) {
        if (!rightAlt && !ctrl && shift && key == 0x78)
            return alt ? "\x1b[20;4~" : "\x1b[20;2~";
        if (!rightAlt && !ctrl && !shift && alt && key == 0x49)
            return "\x1bi";
        if (!rightAlt && ctrl && !shift && alt && key == 0x50)
            return "\x1b[112;7u";
        if (!rightAlt && !ctrl && shift && alt && (key == 0x43 || key == 0x50))
            return "\x1b[" + (key == 0x43 ? "99" : "112") + ";4u";
        if (alt) return null; // Preserve AltGr and application Ctrl-Alt bindings.
        if (ctrl && (key == 0x43 || key == 0x50 || key == 0x56))
            return "\x1b[" + (key == 0x43 ? "99" : key == 0x50 ? "112" : "118") + (shift ? ";6u" : ";5u");
        if (ctrl && (key == 0x24 || key == 0x23))
            return "\x1b[" + (key == 0x24 ? "1" : "4") + (shift ? ";6~" : ";5~");
        if (ctrl && !shift) {
            switch (key) {
                case 0x0D: return "\x1b[13;5u";   // Ctrl-Enter
                case 0x08: return "\x1b[127;5u";  // Ctrl-Backspace
                case 0x2E: return "\x1b[3;5~";    // Ctrl-Delete
                case 0x21: return "\x1b[5;5~";    // Ctrl-PageUp
                case 0x22: return "\x1b[6;5~";    // Ctrl-PageDown
                case 0xBB: return "\x1b[61;5u";   // Ctrl+= (OEM plus/equal key)
            }
        }
        if (shift && !ctrl) {
            if (key == 0x21) return "\x1b[5;2~";
            if (key == 0x22) return "\x1b[6;2~";
        }
        return null;
    }

    public static string TranslateConsole(uint key, bool ctrl, bool shift, bool alt, bool rightAlt = false) {
        string sequence = Translate(key, ctrl, shift, alt, rightAlt);
        if (sequence != null || alt) return sequence;
        // Console selection/scrollback and Windows Terminal's F11 fullscreen
        // binding must not consume the application's shortcuts.
        if (!ctrl && !shift && key == 0x7A) return "\x1b[23~";
        if (ctrl || shift) {
            string final;
            switch (key) {
                case 0x26: final = "A"; break;
                case 0x28: final = "B"; break;
                case 0x27: final = "C"; break;
                case 0x25: final = "D"; break;
                case 0x24: final = "H"; break;
                case 0x23: final = "F"; break;
                default: return null;
            }
            return "\x1b[1;" + (1 + (shift ? 1 : 0) + (ctrl ? 4 : 0)) + final;
        }
        return null;
    }

    private static string WindowClass(IntPtr window) {
        var name = new StringBuilder(64);
        return GetClassName(window, name, name.Capacity) != 0 ? name.ToString() : "";
    }

    public static bool IsPuttyWindow(IntPtr window) {
        return WindowClass(window) == "PuTTY";
    }

    public static bool IsTerminalWindow(IntPtr window) {
        string name = WindowClass(window);
        return name == "PuTTY" || name == "ConsoleWindowClass" || name == "CASCADIA_HOSTING_WINDOW_CLASS";
    }

    [DllImport("user32.dll")]
    private static extern IntPtr GetKeyboardLayout(uint thread);
    [DllImport("user32.dll", EntryPoint="MapVirtualKeyExW")]
    private static extern uint MapVirtualKeyEx(uint key, uint kind, IntPtr layout);
    public static bool Forward(IntPtr window, string sequence) {
        if (!IsTerminalWindow(window) || sequence == null) return false;
        bool windowsTerminal = WindowClass(window) == "CASCADIA_HOSTING_WINDOW_CLASS";
        uint escapeScan = 0;
        if (windowsTerminal) {
            // Windows Terminal receives text in its focused XAML input child,
            // not in the outer window. Only target a child of this terminal.
            uint process;
            var gui = new GuiThread();
            gui.size = (uint)Marshal.SizeOf(gui);
            if (!GetGUIThreadInfo(GetWindowThreadProcessId(window, out process), ref gui)
                || !IsChild(window, gui.focus)) return false;
            window = gui.focus;
            // Identify Escape as Ctrl+[ instead of Ctrl+Escape. Windows
            // Terminal drops the latter while Ctrl is held. Use this window's
            // keyboard layout without changing physical modifier state.
            escapeScan = MapVirtualKeyEx(0xDB, 0, GetKeyboardLayout(GetWindowThreadProcessId(window, out process)));
            if (escapeScan == 0) return false;
        }
        // Posting text avoids changing physical modifier state, the clipboard,
        // or recursively entering the keyboard hook.
        foreach (char ch in sequence) {
            int param = 1;
            if (windowsTerminal && ch == 27) param |= (int)escapeScan << 16;
            if (!PostMessage(window, 0x0102, new IntPtr(ch), new IntPtr(param))) return false;
        }
        return true;
    }

    private static IntPtr OnKey(int code, IntPtr message, IntPtr data) {
        if (code < 0) return CallNextHookEx(hook, code, message, data);
        var key = (Keyboard)Marshal.PtrToStructure(data, typeof(Keyboard));
        int kind = message.ToInt32();
        bool down = kind == 0x0100 || kind == 0x0104;
        bool up = kind == 0x0101 || kind == 0x0105;
        if (up && Suppressed.Remove(key.key)) return new IntPtr(1);
        if (!down) return CallNextHookEx(hook, code, message, data);
        bool ctrl = GetAsyncKeyState(0x11) < 0;
        bool shift = GetAsyncKeyState(0x10) < 0;
        bool alt = GetAsyncKeyState(0x12) < 0;
        bool rightAlt = GetAsyncKeyState(0xA5) < 0;
        IntPtr window = GetForegroundWindow();
        if (key.key == 0x7B && ctrl && alt && !shift && IsTerminalWindow(window)) {
            if (Suppressed.Add(key.key)) {
                if (window == selectedWindow) {
                    selectedWindow = IntPtr.Zero;
                    Console.WriteLine("plsqlwks shortcuts disabled for this terminal window.");
                } else {
                    selectedWindow = window;
                    GetWindowThreadProcessId(window, out selectedProcess);
                    Console.WriteLine("plsqlwks shortcuts enabled for this terminal window.");
                }
            }
            return new IntPtr(1);
        }
        uint process;
        GetWindowThreadProcessId(window, out process);
        if (window == IntPtr.Zero || window != selectedWindow || process != selectedProcess)
            return Suppressed.Contains(key.key) ? new IntPtr(1) : CallNextHookEx(hook, code, message, data);
        string sequence = IsPuttyWindow(window)
            ? Translate(key.key, ctrl, shift, alt, rightAlt)
            : TranslateConsole(key.key, ctrl, shift, alt, rightAlt);
        if (sequence != null && Forward(window, sequence)) {
            Suppressed.Add(key.key);
            return new IntPtr(1);
        }
        // Keep repeats paired with their suppressed key-up even if focus or
        // modifiers change while the physical key is still held down.
        return Suppressed.Contains(key.key) ? new IntPtr(1) : CallNextHookEx(hook, code, message, data);
    }

    public static void Run() {
        uint thread = GetCurrentThreadId();
        ConsoleCancelEventHandler cancel = delegate(object sender, ConsoleCancelEventArgs args) {
            args.Cancel = true;
            PostThreadMessage(thread, 0x0012, IntPtr.Zero, IntPtr.Zero);
        };
        hook = SetWindowsHookEx(13, Callback, GetModuleHandle(null), 0);
        if (hook == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error());
        Console.CancelKeyPress += cancel;
        try {
            Message message;
            int status;
            while ((status = GetMessage(out message, IntPtr.Zero, 0, 0)) > 0) {
                TranslateMessage(ref message);
                DispatchMessage(ref message);
            }
            if (status < 0) throw new Win32Exception(Marshal.GetLastWin32Error());
        } finally {
            UnhookWindowsHookEx(hook);
            hook = selectedWindow = IntPtr.Zero;
            Suppressed.Clear();
            Console.CancelKeyPress -= cancel;
        }
    }
}
'@

if ($SelfTest) {
    $esc = [char]27
    $cases = @(
        @(0x24, $true, $false, $false, "$esc[1;5~"),
        @(0x23, $true, $false, $false, "$esc[4;5~"),
        @(0x24, $true, $true, $false, "$esc[1;6~"),
        @(0x23, $true, $true, $false, "$esc[4;6~"),
        @(0x43, $true, $false, $false, "$esc[99;5u"),
        @(0x43, $true, $true, $false, "$esc[99;6u"),
        @(0x50, $true, $false, $false, "$esc[112;5u"),
        @(0x50, $true, $true, $false, "$esc[112;6u"),
        @(0x50, $true, $false, $true, "$esc[112;7u"),
        @(0x49, $false, $false, $true, "${esc}i"),
        @(0x49, $true, $false, $true, $null),
        @(0x78, $false, $true, $false, "$esc[20;2~"),
        @(0x78, $false, $true, $true, "$esc[20;4~"),
        @(0x43, $false, $true, $true, "$esc[99;4u"),
        @(0x50, $false, $true, $true, "$esc[112;4u"),
        @(0x56, $true, $false, $false, "$esc[118;5u"),
        @(0x56, $true, $true, $false, "$esc[118;6u"),
        @(0x0D, $true, $false, $false, "$esc[13;5u"),
        @(0x08, $true, $false, $false, "$esc[127;5u"),
        @(0x2E, $true, $false, $false, "$esc[3;5~"),
        @(0x21, $true, $false, $false, "$esc[5;5~"),
        @(0x22, $true, $false, $false, "$esc[6;5~"),
        @(0xBB, $true, $false, $false, "$esc[61;5u"),
        @(0x21, $false, $true, $false, "$esc[5;2~"),
        @(0x22, $false, $true, $false, "$esc[6;2~"),
        @(0x24, $false, $false, $false, $null),
        @(0x0D, $false, $false, $false, $null),
        @(0x08, $false, $false, $false, $null),
        @(0xBB, $true, $false, $true, $null),
        @(0x43, $true, $false, $true, $null),
        @(0x41, $false, $false, $false, $null),
        @(0x21, $true, $true, $false, $null)
    )
    foreach ($case in $cases) {
        $actual = [PlsqlwksPuttyKeys]::Translate($case[0], $case[1], $case[2], $case[3])
        if ($actual -cne $case[4]) { throw "Mapping failed for virtual key $($case[0])" }
        $console = [PlsqlwksPuttyKeys]::TranslateConsole($case[0], $case[1], $case[2], $case[3])
        if ($console -cne $case[4]) { throw "Console mapping failed for virtual key $($case[0])" }
    }
    foreach ($key in @(0x43, 0x49, 0x50, 0x78)) {
        if ([PlsqlwksPuttyKeys]::Translate($key, $false, $false, $true, $true) -ne $null -or
            [PlsqlwksPuttyKeys]::TranslateConsole($key, $false, $false, $true, $true) -ne $null) {
            throw 'AltGr must not activate application shortcuts'
        }
        if ([PlsqlwksPuttyKeys]::Translate($key, $false, $true, $true, $true) -ne $null) {
            throw 'AltGr must not activate clipboard shortcuts'
        }
        if ([PlsqlwksPuttyKeys]::TranslateConsole($key, $false, $true, $true, $true) -ne $null) {
            throw 'Console AltGr must not activate clipboard shortcuts'
        }
        if ([PlsqlwksPuttyKeys]::Translate($key, $true, $false, $true, $true) -ne $null) {
            throw 'Ctrl-AltGr must not activate clipboard shortcuts'
        }
        if ([PlsqlwksPuttyKeys]::TranslateConsole($key, $true, $false, $true, $true) -ne $null) {
            throw 'Console Ctrl-AltGr must not activate clipboard shortcuts'
        }
    }
    $consoleCases = @(
        @(0x7A, $false, $false, $false, "$esc[23~"),
        @(0x7A, $false, $true, $false, $null),
        @(0x26, $false, $true, $false, "$esc[1;2A"),
        @(0x28, $false, $true, $false, "$esc[1;2B"),
        @(0x27, $false, $true, $false, "$esc[1;2C"),
        @(0x25, $false, $true, $false, "$esc[1;2D"),
        @(0x26, $true, $false, $false, "$esc[1;5A"),
        @(0x28, $true, $false, $false, "$esc[1;5B"),
        @(0x27, $true, $false, $false, "$esc[1;5C"),
        @(0x25, $true, $false, $false, "$esc[1;5D"),
        @(0x26, $true, $true, $false, "$esc[1;6A"),
        @(0x28, $true, $true, $false, "$esc[1;6B"),
        @(0x27, $true, $true, $false, "$esc[1;6C"),
        @(0x25, $true, $true, $false, "$esc[1;6D"),
        @(0x24, $false, $true, $false, "$esc[1;2H"),
        @(0x23, $false, $true, $false, "$esc[1;2F"),
        @(0x26, $false, $false, $false, $null),
        @(0x26, $true, $false, $true, $null)
    )
    foreach ($case in $consoleCases) {
        $actual = [PlsqlwksPuttyKeys]::TranslateConsole($case[0], $case[1], $case[2], $case[3])
        if ($actual -cne $case[4]) { throw "Console mapping failed for virtual key $($case[0])" }
    }
    if ([PlsqlwksPuttyKeys]::Forward([IntPtr]::Zero, 'x')) { throw 'Invalid window accepted' }
    Write-Output "Windows helper: $($cases.Count) PuTTY mappings, $($cases.Count + $consoleCases.Count) console mappings and invalid-window guard passed."
} else {
    Write-Output 'Focus the plsqlwks terminal and press Ctrl+Alt+F12 to enable or disable shortcuts.'
    Write-Output 'Supported: PuTTY, Command Prompt with SSH/WSL, and Windows Terminal with SSH/WSL.'
    Write-Output 'Only the selected window is remapped. Use a dedicated window; disable before changing tabs, panes or programs.'
    Write-Output 'Keep this console open. Press Ctrl+C here to stop the helper.'
    [PlsqlwksPuttyKeys]::Run()
}
