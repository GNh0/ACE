// x86 ORCA helper used by pb_mcp.py when a PBL cannot be read directly.
// Build: C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe /nologo /platform:x86 /optimize /out:PblExporter.exe PblExporter.cs
// Usage: PblExporter.exe <orca dll> <pbl> <list|export|exportall> <output dir> <ansi|unicode> [object]
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

class PblExporter
{
    [DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)]
    static extern IntPtr LoadLibraryW(string path);
    [DllImport("kernel32.dll", CharSet=CharSet.Ansi, ExactSpelling=true, SetLastError=true)]
    static extern IntPtr GetProcAddress(IntPtr hModule, string procName);
    [DllImport("kernel32.dll")]
    static extern bool FreeLibrary(IntPtr hModule);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool SetDllDirectoryW(string path);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate IntPtr DelOpen();
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate void   DelClose(IntPtr h);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int    DelLibDir(IntPtr h, IntPtr lib, IntPtr cmt, int cLen, IntPtr cb, IntPtr ud);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int    DelExport(IntPtr h, IntPtr lib, IntPtr entry, int type, IntPtr buf, int bufSz);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate void   DelCB(IntPtr p, IntPtr ud);

    static readonly string[] TN = {"Application","DataWindow","Function","Menu","Query","Structure","UserObject","Window","Pipeline","Project","ProxyObject","Binary"};
    static readonly string[] EX = {".sra",".srd",".srf",".srm",".srq",".srs",".sru",".srw",".srp",".srj",".srx",".bin"};

    struct Obj { public string Name; public int Type; }
    static List<Obj> objs = new List<Obj>();
    static bool uni; static int nOff, tOff, cSz;
    static DelCB cbDel;

    static void CB(IntPtr p, IntPtr ud) {
        try {
            IntPtr np = Marshal.ReadIntPtr(IntPtr.Add(p, nOff));
            string nm = uni ? Marshal.PtrToStringUni(np) : Marshal.PtrToStringAnsi(np);
            int tp = Marshal.ReadInt32(IntPtr.Add(p, tOff));
            if (!string.IsNullOrEmpty(nm)) objs.Add(new Obj{Name=nm, Type=tp});
        } catch {}
    }

    static IntPtr AS(string s) { return uni ? Marshal.StringToHGlobalUni(s) : Marshal.StringToHGlobalAnsi(s); }
    static T GF<T>(IntPtr h, string n) where T:class {
        IntPtr a = GetProcAddress(h, n);
        return a == IntPtr.Zero ? null : (T)(object)Marshal.GetDelegateForFunctionPointer(a, typeof(T));
    }

    static string ErrMsg(int c) {
        switch(c) {
            case -3: return "Object not found";
            case -4: return "Bad library";
            case -7: return "Library I/O error";
            case -10: return "Buffer too small";
            default: return "Error code " + c;
        }
    }

    static int Main(string[] args) {
        if (args.Length < 5) {
            Console.Error.WriteLine("Usage: exe <dll> <pbl> <list|export|exportall> <output-dir> <ansi|unicode> [name]");
            return 1;
        }
        string dll = args[0], pbl = Path.GetFullPath(args[1]), act = args[2].ToLower();
        string outD = Path.GetFullPath(args[3]), apiMode = args[4].ToLower();
        string tgt = args.Length > 5 ? args[5] : null;

        if (apiMode == "ansi") { uni = false; cSz = 1; nOff = 264; tOff = 268; }
        else if (apiMode == "unicode") { uni = true; cSz = 2; nOff = 520; tOff = 524; }
        else { Console.Error.WriteLine("[ERROR] Invalid API mode: " + apiMode); return 1; }

        if (act != "list" && act != "export" && act != "exportall") {
            Console.Error.WriteLine("[ERROR] Invalid action: " + act);
            return 1;
        }

        if (!File.Exists(pbl)) { Console.Error.WriteLine("[ERROR] PBL not found: " + pbl); return 1; }

        SetDllDirectoryW(Path.GetDirectoryName(Path.GetFullPath(dll)));
        IntPtr hL = LoadLibraryW(Path.GetFullPath(dll));
        if (hL == IntPtr.Zero) { Console.Error.WriteLine("[ERROR] DLL load failed (err:" + Marshal.GetLastWin32Error() + ")"); return 1; }

        try {
            var fO = GF<DelOpen>(hL, "PBORCA_SessionOpen");
            var fC = GF<DelClose>(hL, "PBORCA_SessionClose");
            var fD = GF<DelLibDir>(hL, "PBORCA_LibraryDirectory");
            var fE = GF<DelExport>(hL, "PBORCA_LibraryEntryExport");
            if (fO == null || fC == null || fD == null) {
                Console.Error.WriteLine("[ERROR] ORCA function not found"); return 1;
            }

            IntPtr hS = fO();
            if (hS == IntPtr.Zero) { Console.Error.WriteLine("[ERROR] Session open failed"); return 1; }

            try {
                cbDel = new DelCB(CB);
                IntPtr cbP = Marshal.GetFunctionPointerForDelegate(cbDel);
                IntPtr pL = AS(pbl);
                IntPtr pC = Marshal.AllocHGlobal(2048 * cSz);
                int rc = fD(hS, pL, pC, 2048, cbP, IntPtr.Zero);
                Marshal.FreeHGlobal(pC);
                Marshal.FreeHGlobal(pL);
                if (rc != 0) { Console.Error.WriteLine("[ERROR] LibraryDirectory failed: " + ErrMsg(rc)); return 1; }

                if (act == "list") {
                    Console.WriteLine();
                    Console.WriteLine("=== Object List ===");
                    Console.WriteLine("File: " + pbl);
                    Console.WriteLine(new string('-', 65));
                    Console.WriteLine(String.Format("  {0,-35} {1,-15} {2}", "Name", "Type", "Ext"));
                    Console.WriteLine(new string('-', 65));
                    foreach (var o in objs) {
                        string tn = o.Type >= 0 && o.Type < TN.Length ? TN[o.Type] : "Unknown";
                        string ex = o.Type >= 0 && o.Type < EX.Length ? EX[o.Type] : ".?";
                        Console.WriteLine(String.Format("  {0,-35} {1,-15} {2}", o.Name, tn, ex));
                    }
                    Console.WriteLine(new string('-', 65));
                    Console.WriteLine("Total: " + objs.Count + " objects");
                }
                else if (act == "export" || act == "exportall") {
                    if (fE == null) { Console.Error.WriteLine("[ERROR] Export function not found"); return 1; }
                    if (!Directory.Exists(outD)) Directory.CreateDirectory(outD);
                    int ok = 0, fail = 0, skip = 0, matched = 0;
                    Console.WriteLine();
                    Console.WriteLine("=== Export Start ===");
                    Console.WriteLine("Output: " + outD);
                    Console.WriteLine();

                    foreach (var o in objs) {
                        if (o.Type == 11) { skip++; continue; }
                        if (o.Name.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 || o.Name.Trim('.').Length == 0) {
                            Console.Error.WriteLine("  [FAIL] " + o.Name + " -> unsafe file name"); fail++; continue;
                        }
                        if (act == "export" && tgt != null && !o.Name.Equals(tgt, StringComparison.OrdinalIgnoreCase)) continue;
                        matched++;

                        int bSz = 10 * 1024 * 1024;
                        IntPtr buf = Marshal.AllocHGlobal(bSz * cSz);
                        try {
                            IntPtr pL2 = AS(pbl);
                            IntPtr pE = AS(o.Name);
                            int r2 = fE(hS, pL2, pE, o.Type, buf, bSz);
                            Marshal.FreeHGlobal(pL2);
                            Marshal.FreeHGlobal(pE);

                            if (r2 == 0) {
                                string src = uni ? Marshal.PtrToStringUni(buf) : Marshal.PtrToStringAnsi(buf);
                                string ext = o.Type >= 0 && o.Type < EX.Length ? EX[o.Type] : ".txt";
                                string fp = Path.Combine(outD, o.Name + ext);
                                File.WriteAllText(fp, src, new UTF8Encoding(true));
                                Console.WriteLine("  [OK]   " + o.Name + ext);
                                ok++;
                            } else {
                                Console.Error.WriteLine("  [FAIL] " + o.Name + " -> " + ErrMsg(r2));
                                fail++;
                            }
                        } finally { Marshal.FreeHGlobal(buf); }
                    }
                    Console.WriteLine();
                    Console.WriteLine("Done: OK=" + ok + " / FAIL=" + fail + " / SKIP=" + skip);
                    if (act == "export" && matched == 0) {
                        Console.Error.WriteLine("[ERROR] '" + tgt + "' not found. Use 'list' first.");
                        return 4;
                    }
                    if (fail > 0) return 5;
                }
            } finally { fC(hS); }
        } finally { FreeLibrary(hL); }
        return 0;
    }
}
