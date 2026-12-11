"""C#-WPF-Ausgabe des Designers: <Name>.xaml (immer neu erzeugt), <Name>.Designer.cs (Ereignis-Adapter und Dialog-Methoden, immer neu)
und <Name>.xaml.cs (Benutzerklasse, einmalig angelegt). Ereignisse sind partielle Methoden: Wer sie nicht umsetzt, erzeugt keinen Code.
NumericUpDown/DoubleSpinBox gibt es in WPF nicht; dafür erzeugt der Designer einmalig VdsControls.cs mit einem kleinen NumericBox."""
import re
from pathlib import Path
from xml.sax.saxutils import escape

from .. import layouts
from ..controls import BY_TYPE
from . import base

SUPPORTED = {"Button", "Label", "TextBox", "RichTextBox", "CheckBox", "RadioButton", "ComboBox", "ListBox", "NumericUpDown", "DoubleSpinBox", "TrackBar",
             "ProgressBar", "Line", "PictureBox", "DateEdit", "TimeEdit", "DateTimeEdit", "CalendarWidget", "GroupBox", "Panel", "TabWidget",
             "ToolButton", "CommandLinkButton", "Dial", "ScrollBar", "LcdNumber", "TextBrowser", "TableWidget", "TableView", "TreeWidget", "TreeView",
             "ListView", "FontComboBox", "KeySequenceEdit", "MenuBar", "StatusBar", "DialogButtonBox"}
COMPONENTS = {"OpenFileDialog", "SaveFileDialog", "FolderBrowserDialog", "MessageBox"}
NUMERIC = ("NumericUpDown", "DoubleSpinBox")
TB = "System.Windows.Controls.Primitives"
# Steuerelement -> [(XAML-Ereignis, Argumenttyp des Handlers)], Adapter-Aufruf und Parameter der partiellen Methode
EVENTS = {
    "Button": ([("Click", "RoutedEventArgs")], "", ""), "ToolButton": ([("Click", "RoutedEventArgs")], "", ""),
    "CommandLinkButton": ([("Click", "RoutedEventArgs")], "", ""),
    "CheckBox": ([("Checked", "RoutedEventArgs"), ("Unchecked", "RoutedEventArgs")], f"(({TB}.ToggleButton)sender).IsChecked == true", "bool isChecked"),
    "RadioButton": ([("Checked", "RoutedEventArgs"), ("Unchecked", "RoutedEventArgs")], f"(({TB}.ToggleButton)sender).IsChecked == true", "bool isChecked"),
    "ComboBox": ([("SelectionChanged", "SelectionChangedEventArgs")], f"(({TB}.Selector)sender).SelectedIndex", "int index"),
    "ListBox": ([("SelectionChanged", "SelectionChangedEventArgs")], "", ""),
    "NumericUpDown": ([("ValueChanged", "EventArgs")], "(int)((NumericBox)sender).Value", "int value"),
    "DoubleSpinBox": ([("ValueChanged", "EventArgs")], "((NumericBox)sender).Value", "double value"),
    "TrackBar": ([("ValueChanged", "RoutedPropertyChangedEventArgs<double>")], "(int)e.NewValue", "int value"),
    "Dial": ([("ValueChanged", "RoutedPropertyChangedEventArgs<double>")], "(int)e.NewValue", "int value"),
    "ScrollBar": ([("ValueChanged", "RoutedPropertyChangedEventArgs<double>")], "(int)e.NewValue", "int value"),
    "TabWidget": ([("SelectionChanged", "SelectionChangedEventArgs")], "((TabControl)sender).SelectedIndex", "int index"),
    "TextBox": ([("TextChanged", "TextChangedEventArgs")], "((TextBox)sender).Text", "string text"),
    "DateEdit": ([("SelectedDateChanged", "SelectionChangedEventArgs")], "((DatePicker)sender).SelectedDate", "DateTime? date"),
    "DateTimeEdit": ([("SelectedDateChanged", "SelectionChangedEventArgs")], "((DatePicker)sender).SelectedDate", "DateTime? date"),
    "CalendarWidget": ([("SelectedDatesChanged", "SelectionChangedEventArgs")], "", ""),
    "TreeWidget": ([("SelectedItemChanged", "RoutedPropertyChangedEventArgs<object>")], "", ""),
    "TableWidget": ([("SelectionChanged", "SelectionChangedEventArgs")], "", ""),
}
PASSWORD_EVENT = ([("PasswordChanged", "RoutedEventArgs")], "((PasswordBox)sender).Password", "string text")
GUARDED = {"SelectionChangedEventArgs"}                # Auswahl-Ereignisse steigen aus Kindelementen auf (z. B. ComboBox im Tab)
ALIGN = {"Links": "Left", "Mitte": "Center", "Rechts": "Right"}


def names(stem: str) -> str:
    n = re.sub(r"\W", "_", stem)
    return ("C" + n) if not n or not n[0].isalpha() else n[0].upper() + n[1:]


def namespace_for(form_path: Path) -> str:
    """Namensraum aus der .csproj (RootNamespace, sonst Dateiname) im Formularordner oder darüber; sonst „App“."""
    folder = Path(form_path).resolve().parent
    for d in [folder, *list(folder.parents)[:3]]:
        for proj in sorted(d.glob("*.csproj")):
            try:
                m = re.search(r"<RootNamespace>\s*([^<\s]+)\s*</RootNamespace>", proj.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            ns = m.group(1) if m else proj.stem
            ns = re.sub(r"[^\w.]", "_", ns)
            return ns if ns and not ns[0].isdigit() else "_" + ns
    return "App"


def q(s) -> str:
    """Attributwert für XAML (ohne Anführungszeichen drumherum)."""
    out = escape(str(s), {'"': "&quot;", "\n": "&#10;", "\r": "", "\t": "&#9;"})
    return "{}" + out if out.startswith("{") else out


def cs_str(s) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "").replace("\t", "\\t") + '"'


def is_color(s) -> bool:
    return bool(re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", str(s or "")))


def num(v) -> str:
    v = float(v)
    return str(int(v)) if v == int(v) else f"{v:.2f}".rstrip("0").rstrip(".")


def handler_of(control: dict):
    """(Name, Parameter) der partiellen Methode für das Standardereignis oder None."""
    spec = BY_TYPE[control["type"]]
    if not spec.event or control["type"] not in EVENTS:
        return None
    ev = PASSWORD_EVENT if control["type"] == "TextBox" and control["props"].get("password") else EVENTS[control["type"]]
    return base.event_name(control["name"], spec.event[1]), ev[2]


class Ctx:
    def __init__(self):
        self.handlers = []          # (Methodenname, Parameter, [(XAML-Ereignis, Adaptername, Argumenttyp)], Aufrufargument)
        self.numeric = False
        self.lines = []

    def add(self, depth: int, text: str):
        self.lines.append("    " * depth + text)


def element(ctx: Ctx, depth: int, tag: str, attrs: list, children=None):
    """Schreibt <tag a="b" …/> oder mit Kindern; children ist eine Funktion, die Zeilen über ctx.add(depth+1, …) schreibt."""
    head = f"<{tag}" + "".join(f' {k}="{v}"' for k, v in attrs)
    if children is None:
        ctx.add(depth, head + " />")
        return
    ctx.add(depth, head + ">")
    children(depth + 1)
    ctx.add(depth, f"</{tag}>")


def panel_attrs(src: dict) -> tuple:
    mode, spacing, margin, cols = layouts.cfg(src)
    if mode == "Keine":
        return "Canvas", []
    if mode == "Raster":
        return "UniformGrid", [("Columns", cols), ("Margin", margin)]
    return "StackPanel", [("Orientation", "Vertical" if mode == "Vertikal" else "Horizontal"), ("Margin", margin)]


def placement(c: dict, mode: str, spacing: int, first: bool) -> list:
    if mode == "Keine":
        return [("Canvas.Left", c["x"]), ("Canvas.Top", c["y"]), ("Width", c["w"]), ("Height", c["h"])]
    a = [("Width", c["w"]), ("Height", c["h"]), ("HorizontalAlignment", "Left"), ("VerticalAlignment", "Top")]
    if mode == "Raster":
        return a + [("Margin", max(spacing // 2, 0))]
    if not first and spacing:
        a.append(("Margin", f"0,{spacing},0,0" if mode == "Vertikal" else f"{spacing},0,0,0"))
    return a


def common(p: dict, text_decor=False) -> list:
    a = []
    if p.get("tooltip"):
        a.append(("ToolTip", q(p["tooltip"])))
    if p.get("enabled") is False:
        a.append(("IsEnabled", "False"))
    if p.get("visible") is False:
        a.append(("Visibility", "Collapsed"))
    f = base.font_of(p)
    if f:
        if f["family"]:
            a.append(("FontFamily", q(f["family"])))
        a.append(("FontSize", num(round(f["size"] * 96 / 72, 1))))
        if f["bold"]:
            a.append(("FontWeight", "Bold"))
        if f["italic"]:
            a.append(("FontStyle", "Italic"))
        if text_decor and (f["underline"] or f["strike"]):
            a.append(("TextDecorations", "Underline" if f["underline"] else "Strikethrough"))
    if is_color(p.get("fore_color")):
        a.append(("Foreground", p["fore_color"]))
    if is_color(p.get("back_color")):
        a.append(("Background", p["back_color"]))
    return a


def wire(ctx: Ctx, c: dict) -> list:
    """XAML-Attribute für das Standardereignis; merkt sich Adapter und partielle Methode für die .Designer.cs."""
    h = handler_of(c)
    if not h:
        return []
    t, name = c["type"], c["name"]
    events, call, params = PASSWORD_EVENT if t == "TextBox" and c["props"].get("password") else EVENTS[t]
    adapter = f"{name}_{'Toggled' if t in ('CheckBox', 'RadioButton') else events[0][0]}"
    ctx.handlers.append((h[0], params, adapter, events[0][1], call))
    return [(xe, adapter) for xe, _ in events]


def items_of(p: dict) -> list:
    return [str(i) for i in p.get("items") or []]


def emit_control(ctx: Ctx, model: dict, c: dict, depth: int, mode: str, spacing: int, first: bool):
    t, p, name = c["type"], c["props"], c["name"]
    pl = placement(c, mode, spacing, first)
    nm = [("x:Name", name)]
    ev = wire(ctx, c)

    def attrs(own, text_decor=False):
        merged = {}
        for k, v in nm + pl + own + common(p, text_decor) + ev:
            merged[k] = v                      # eigene Farben/Schrift des Controls überschreiben die Voreinstellung
        return list(merged.items())

    if t in ("Button", "ToolButton", "CommandLinkButton"):
        own = [("Content", q(p.get("text", "")))]
        if p.get("flat") and not is_color(p.get("back_color")):
            own += [("Background", "Transparent"), ("BorderThickness", "0")]
        element(ctx, depth, "Button", attrs(own))
    elif t == "Label":
        own = [("Text", q(p.get("text", "")))]
        if p.get("word_wrap"):
            own.append(("TextWrapping", "Wrap"))
        if p.get("alignment") in ALIGN:
            own.append(("TextAlignment", ALIGN[p["alignment"]]))
        element(ctx, depth, "TextBlock", attrs(own, True))
    elif t in ("TextBox", "KeySequenceEdit"):
        if p.get("password"):
            element(ctx, depth, "PasswordBox", attrs([("Password", q(p.get("text", "")))]))
        else:
            own = [("Text", q(p.get("text", ""))), ("VerticalContentAlignment", "Center")]
            if p.get("readonly"):
                own.append(("IsReadOnly", "True"))
            if p.get("alignment") in ALIGN:
                own.append(("TextAlignment", ALIGN[p["alignment"]]))
            element(ctx, depth, "TextBox", attrs(own))
    elif t in ("RichTextBox", "TextBrowser"):
        own = [("Text", q(p.get("text", ""))), ("AcceptsReturn", "True"), ("TextWrapping", "Wrap"), ("VerticalScrollBarVisibility", "Auto")]
        if p.get("readonly") or t == "TextBrowser":
            own.append(("IsReadOnly", "True"))
        element(ctx, depth, "TextBox", attrs(own))
    elif t in ("CheckBox", "RadioButton"):
        own = [("Content", q(p.get("text", "")))]
        if t == "RadioButton":
            own.append(("GroupName", f"group_{c.get('parent') or 'root'}_{c.get('tab', 0)}"))
        if p.get("checked"):
            own.append(("IsChecked", "True"))
        element(ctx, depth, t, attrs(own))
    elif t in ("ComboBox", "ListBox"):
        items = items_of(p)
        own = [("SelectedIndex", "0")] if t == "ComboBox" and items else []
        item_tag = "ComboBoxItem" if t == "ComboBox" else "ListBoxItem"
        element(ctx, depth, t, attrs(own), (lambda d: [element(ctx, d, item_tag, [("Content", q(i))]) for i in items]) if items else None)
    elif t in NUMERIC:
        ctx.numeric = True
        dbl = t == "DoubleSpinBox"
        own = [("Minimum", num(p.get("minimum", 0))), ("Maximum", num(p.get("maximum", 100))), ("Step", "0.1" if dbl else "1"),
               ("Decimals", "2" if dbl else "0"), ("Value", num(p.get("value", 0)))]
        element(ctx, depth, "vds:NumericBox", attrs(own))
    elif t in ("TrackBar", "Dial", "ScrollBar", "ProgressBar"):
        tag = {"TrackBar": "Slider", "Dial": "Slider", "ScrollBar": "ScrollBar", "ProgressBar": "ProgressBar"}[t]
        own = [("Minimum", num(p.get("minimum", 0))), ("Maximum", num(p.get("maximum", 100))), ("Value", num(p.get("value", 0)))]
        if t != "ProgressBar":
            own.append(("Orientation", "Vertical" if p.get("orientation") == "Vertical" else "Horizontal"))
        element(ctx, depth, tag, attrs(own))
    elif t == "Line":
        element(ctx, depth, "Border", attrs([("Background", "#888888")]))
    elif t == "PictureBox":
        own = [("Stretch", "Uniform")] + ([("Source", q(p["image"]))] if p.get("image") else [])
        element(ctx, depth, "Image", attrs(own))
    elif t in ("DateEdit", "DateTimeEdit"):
        element(ctx, depth, "DatePicker", attrs([]))
    elif t == "TimeEdit":
        element(ctx, depth, "TextBox", attrs([("Text", "12:00"), ("VerticalContentAlignment", "Center")]))
    elif t == "CalendarWidget":
        element(ctx, depth, "Calendar", attrs([]))
    elif t == "LcdNumber":
        own = [("Text", q(p.get("value", 0))), ("FontFamily", "Consolas"), ("Background", "Black"), ("Foreground", "#7CFC00"),
               ("FontSize", num(max(14, c["h"] - 12))), ("TextAlignment", "Right"), ("Padding", "4,0")]
        element(ctx, depth, "TextBlock", attrs(own, True))
    elif t in ("TableWidget", "TableView"):
        cols = int(p.get("columns", 3)) if t == "TableWidget" else 0
        own = [("AutoGenerateColumns", "False"), ("CanUserAddRows", "False")]
        element(ctx, depth, "DataGrid", attrs(own),
                (lambda d: [element(ctx, d, "DataGridTextColumn", [("Header", f"Spalte {i + 1}")]) for i in range(cols)]) if cols else None)
    elif t in ("TreeWidget", "TreeView"):
        items = items_of(p) if t == "TreeWidget" else []
        element(ctx, depth, "TreeView", attrs([]), (lambda d: [element(ctx, d, "TreeViewItem", [("Header", q(i))]) for i in items]) if items else None)
    elif t == "ListView":
        element(ctx, depth, "ListView", attrs([]))
    elif t == "FontComboBox":
        element(ctx, depth, "ComboBox", attrs([("ItemsSource", "{x:Static Fonts.SystemFontFamilies}"), ("SelectedIndex", "0")]))
    elif t == "MenuBar":
        items = items_of(p)
        element(ctx, depth, "Menu", attrs([]), (lambda d: [element(ctx, d, "MenuItem", [("Header", q(i))]) for i in items]) if items else None)
    elif t == "StatusBar":
        element(ctx, depth, "StatusBar", attrs([]), lambda d: element(ctx, d, "StatusBarItem", [("Content", q(p.get("text", "")))]))
    elif t == "DialogButtonBox":
        def buttons(d):
            element(ctx, d, "Button", [("Content", "OK"), ("Width", "75"), ("Margin", "0,0,6,0"), ("IsDefault", "True")])
            element(ctx, d, "Button", [("Content", "Abbrechen"), ("Width", "75"), ("IsCancel", "True")])
        element(ctx, depth, "StackPanel", attrs([("Orientation", "Horizontal"), ("FlowDirection", "RightToLeft")]), buttons)
    elif t in ("GroupBox", "Panel"):
        tag, pattrs = panel_attrs(p)

        def inner(d):
            element(ctx, d, tag, pattrs, lambda dd: emit_level(ctx, model, name, None, dd))
        if t == "GroupBox":
            element(ctx, depth, "GroupBox", attrs([("Header", q(p.get("title", "")))]), inner)
        else:
            element(ctx, depth, "Border", attrs([("BorderBrush", "#999999"), ("BorderThickness", "1")]), inner)
    elif t == "TabWidget":
        tag, pattrs = panel_attrs(p)
        titles = layouts.tab_titles(p)
        cur = min(max(int(p.get("current", 0)), 0), len(titles) - 1)

        def tabs(d):
            for i, title in enumerate(titles):
                element(ctx, d, "TabItem", [("Header", q(title))],
                        lambda dd, i=i: element(ctx, dd, tag, pattrs, lambda d3, i=i: emit_level(ctx, model, name, i, d3)))
        element(ctx, depth, "TabControl", attrs([("SelectedIndex", cur)]), tabs)


def emit_level(ctx: Ctx, model: dict, parent, tab, depth: int):
    src = model if parent is None else layouts.by_name(model)[parent]["props"]
    mode, spacing = layouts.cfg(src)[0], layouts.cfg(src)[1]
    first = True
    for c in base.kids(model, parent, tab):
        if c["type"] not in SUPPORTED:
            continue
        emit_control(ctx, model, c, depth, mode, spacing, first)
        first = False


def xaml_source(model: dict, comp: str, ns: str) -> tuple:
    """(XAML-Text, Ctx) – das Ctx liefert Adapter und Hinweise für die .Designer.cs."""
    layouts.normalize(model)
    ctx = Ctx()
    tag, pattrs = panel_attrs(model)
    ctx.add(1, f"<{tag}" + "".join(f' {k}="{v}"' for k, v in pattrs) + ">")
    emit_level(ctx, model, None, None, 2)
    ctx.add(1, f"</{tag}>")
    body = ctx.lines
    head = [f"<!-- {base.HEADER_LINE} -->", f'<Window x:Class="{ns}.{comp}"',
            '        xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"',
            '        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"']
    if ctx.numeric:
        head.append(f'        xmlns:vds="clr-namespace:{ns}"')
    title = q(model.get("title", comp))
    size = f'        Title="{title}" Width="{int(model["width"]) + 16}" Height="{int(model["height"]) + 39}" WindowStartupLocation="CenterScreen"'
    if is_color(model.get("back_color")):
        size += f' Background="{model["back_color"]}"'
    return "\n".join(head + [size + ">"] + body + ["</Window>", ""]), ctx


def qt_filter(f: str) -> str:
    """„Text (*.txt *.md);;Alle (*)“ -> „Text|*.txt;*.md|Alle|*.*“"""
    parts = []
    for item in str(f or "").split(";;"):
        m = re.match(r"\s*(.*?)\s*\(([^)]*)\)\s*$", item)
        if not m:
            continue
        pats = [x for x in m.group(2).split() if x] or ["*"]
        parts += [m.group(1) or "Dateien", ";".join("*.*" if x == "*" else x for x in pats)]
    return "|".join(parts) or "Alle Dateien|*.*"


def component_method(c: dict) -> str:
    t, n, p = c["type"], c["name"], c["props"]
    s = lambda k: cs_str(p.get(k, ""))
    if t in ("OpenFileDialog", "SaveFileDialog"):
        cls = "Microsoft.Win32." + t
        extra = "Multiselect = true, " if p.get("multiselect") else ""
        if p.get("directory"):
            extra += f"InitialDirectory = {s('directory')}, "
        if t == "SaveFileDialog" and p.get("default_suffix"):
            extra += f"DefaultExt = {s('default_suffix')}, "
        multi = t == "OpenFileDialog" and p.get("multiselect")
        ret = "string[]?" if multi else "string?"
        got = "d.FileNames" if multi else "d.FileName"
        return (f"\n    /// <summary>{t}: Auswahl oder null bei Abbruch.</summary>\n    protected {ret} {n}()\n    {{\n"
                f"        var d = new {cls} {{ Title = {s('title')}, Filter = {cs_str(qt_filter(p.get('filter')))}, {extra}}};\n"
                f"        return d.ShowDialog(this) == true ? {got} : null;\n    }}\n")
    if t == "FolderBrowserDialog":
        start = f", InitialDirectory = {s('directory')}" if p.get("directory") else ""
        return (f"\n    /// <summary>Gewählter Ordner oder null bei Abbruch.</summary>\n    protected string? {n}()\n    {{\n"
                f"        var d = new Microsoft.Win32.OpenFolderDialog {{ Title = {s('title')}{start} }};\n"
                f"        return d.ShowDialog(this) == true ? d.FolderName : null;\n    }}\n")
    if t == "MessageBox":
        icon = {"Information": "Information", "Warning": "Warning", "Critical": "Error", "Question": "Question"}.get(p.get("icon"), "Information")
        btn = {"Ok": "OK", "OkCancel": "OKCancel", "YesNo": "YesNo", "YesNoCancel": "YesNoCancel"}.get(p.get("buttons"), "OK")
        return (f"\n    /// <summary>Ergebnis: MessageBoxResult.OK, Yes, No, Cancel …</summary>\n    protected MessageBoxResult {n}()\n    {{\n"
                f"        return MessageBox.Show(this, {s('text')}, {s('title')}, MessageBoxButton.{btn}, MessageBoxImage.{icon});\n    }}\n")
    return ""


def designer_source(model: dict, comp: str, ns: str, ctx: Ctx) -> str:
    notes = base.unsupported(model, SUPPORTED) + [f"{c['name']} ({c['type']})" for c in model.get("components", []) if c["type"] not in COMPONENTS]
    out = [f"// {base.HEADER_LINE}\n"]
    if notes:
        out.append("// Für WPF nicht erzeugt: " + ", ".join(notes) + "\n")
    out.append(f"#nullable enable\nusing System;\nusing System.Windows;\nusing System.Windows.Controls;\n\nnamespace {ns};\n\npublic partial class {comp}\n{{\n")
    for method, params, adapter, argtype, call in ctx.handlers:
        out.append(f"    /// <summary>Ereignis – in {comp}.xaml.cs mit „partial void {method}({params}) {{ … }}“ umsetzen.</summary>\n")
        out.append(f"    partial void {method}({params});\n")
        guard = "        if (!ReferenceEquals(e.OriginalSource, sender)) return;\n" if argtype in GUARDED else ""
        out.append(f"    private void {adapter}(object sender, {argtype} e)\n    {{\n{guard}        {method}({call});\n    }}\n\n")
    for c in model.get("components", []):
        out.append(component_method(c))
    out.append("}\n")
    return "".join(out)


NUMERICBOX = '''// Automatisch von Visual Death Studio erzeugt: kleines Zahlenfeld mit Pfeilen (WPF hat kein NumericUpDown).
#nullable enable
using System;
using System.Globalization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;

namespace __NS__;

public class NumericBox : UserControl
{
    readonly TextBox box = new() { VerticalContentAlignment = VerticalAlignment.Center };
    double value;

    public double Minimum { get; set; } = 0;
    public double Maximum { get; set; } = 100;
    public double Step { get; set; } = 1;
    public int Decimals { get; set; } = 0;
    public event EventHandler? ValueChanged;

    public double Value
    {
        get => value;
        set
        {
            var v = Math.Min(Maximum, Math.Max(Minimum, Math.Round(value, Decimals)));
            var changed = v != this.value;
            this.value = v;
            box.Text = v.ToString("F" + Decimals, CultureInfo.CurrentCulture);
            if (changed) ValueChanged?.Invoke(this, EventArgs.Empty);
        }
    }

    public NumericBox()
    {
        var up = new RepeatButton { Content = Arrow("M0,4 L4,0 L8,4 Z"), Focusable = false, Padding = new Thickness(4, 0, 4, 0) };
        var down = new RepeatButton { Content = Arrow("M0,0 L4,4 L8,0 Z"), Focusable = false, Padding = new Thickness(4, 0, 4, 0) };
        up.Click += (_, _) => Value += Step;
        down.Click += (_, _) => Value -= Step;
        var arrows = new Grid();
        arrows.RowDefinitions.Add(new RowDefinition());
        arrows.RowDefinitions.Add(new RowDefinition());
        Grid.SetRow(down, 1);
        arrows.Children.Add(up);
        arrows.Children.Add(down);
        var grid = new Grid();
        grid.ColumnDefinitions.Add(new ColumnDefinition());
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        Grid.SetColumn(arrows, 1);
        grid.Children.Add(box);
        grid.Children.Add(arrows);
        Content = grid;
        box.LostFocus += (_, _) => Commit();
        box.KeyDown += (_, e) =>
        {
            if (e.Key == Key.Enter) Commit();
            else if (e.Key == Key.Up) Value += Step;
            else if (e.Key == Key.Down) Value -= Step;
        };
        MouseWheel += (_, e) => Value += e.Delta > 0 ? Step : -Step;
    }

    static System.Windows.Shapes.Path Arrow(string data) =>
        new() { Data = Geometry.Parse(data), Fill = SystemColors.ControlTextBrush, Stretch = Stretch.None };

    void Commit()
    {
        if (double.TryParse(box.Text, NumberStyles.Float, CultureInfo.CurrentCulture, out var v)) Value = v;
        else Value = value;
    }
}
'''


def user_source(comp: str, ns: str) -> str:
    return (f"using System.Windows;\n\nnamespace {ns};\n\npublic partial class {comp} : Window\n{{\n    public {comp}()\n    {{\n        InitializeComponent();\n    }}\n}}\n")


def write(form_path: Path, model: dict) -> Path:
    stem = form_path.name[: -len(".form.json")]
    comp, ns = names(stem), namespace_for(form_path)
    folder = form_path.parent
    xaml, ctx = xaml_source(model, comp, ns)
    (folder / f"{comp}.xaml").write_text(xaml, encoding="utf-8")
    (folder / f"{comp}.Designer.cs").write_text(designer_source(model, comp, ns, ctx), encoding="utf-8")
    if ctx.numeric:
        (folder / "VdsControls.cs").write_text(NUMERICBOX.replace("__NS__", ns), encoding="utf-8")
    user = folder / f"{comp}.xaml.cs"
    if not user.exists():
        user.write_text(user_source(comp, ns), encoding="utf-8")
    return user


def add_handler(user_file: Path, handler: str, params: str) -> int:
    text = user_file.read_text(encoding="utf-8")
    pat = re.compile(rf"\bpartial\s+void\s+{re.escape(handler)}\s*\(")
    if not pat.search(text):
        stub = f"\n    partial void {handler}({params})\n    {{\n    }}\n"
        i = text.rstrip().rfind("}")
        text = text[:i].rstrip("\n") + "\n" + stub + text[i:]
        user_file.write_text(text, encoding="utf-8")
    return text[: pat.search(text).start()].count("\n") + 1
