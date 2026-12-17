//! ratatui rendering for the debugger — pure functions of [`App`].

use ratatui::layout::{Alignment, Constraint, Direction, Layout, Rect};
use ratatui::style::{Color, Modifier, Style};
use ratatui::text::{Line, Span, Text};
use ratatui::widgets::{Block, Borders, Paragraph};

use crate::app::{App, Mode};
use crate::ffi::FSM_STATES;

// muted dark theme with teal accent; flags pop in amber.
const BG: Color = Color::Rgb(0x0d, 0x0d, 0x12);
const PANEL_BG: Color = Color::Rgb(0x10, 0x10, 0x18);
const BORDER: Color = Color::Rgb(0x26, 0x26, 0x2e);
const TEXT: Color = Color::Rgb(0xd8, 0xd8, 0xd8);
const DIM: Color = Color::Rgb(0x6a, 0x6a, 0x74);
const ACCENT: Color = Color::Rgb(0x4d, 0xd0, 0xe1);
const ACCENT2: Color = Color::Rgb(0x7e, 0xe7, 0x87);
const AMBER: Color = Color::Rgb(0xff, 0xd5, 0x4a);
const RED: Color = Color::Rgb(0xff, 0x6b, 0x6b);
const CYAN_BG: Color = Color::Rgb(0x14, 0x26, 0x2e);
const PROG_BG: Color = Color::Rgb(0x12, 0x1d, 0x28);

fn accent() -> Style { Style::default().fg(ACCENT) }
fn accent_bold() -> Style { Style::default().fg(ACCENT).add_modifier(Modifier::BOLD) }
fn dim() -> Style { Style::default().fg(DIM) }
fn amber_bold() -> Style { Style::default().fg(AMBER).add_modifier(Modifier::BOLD) }
fn base_text() -> Style { Style::default().fg(TEXT).bg(BG) }

fn bordered(title: &str) -> Block<'static> {
    Block::default()
        .borders(Borders::ALL)
        .border_style(Style::default().fg(BORDER))
        .style(Style::default().bg(PANEL_BG))
        .title(Span::styled(format!(" {title} "), accent_bold()))
}

// ------------------------------------------------------------ main render

pub fn render(frame: &mut ratatui::Frame, app: &App) {
    let area = frame.area();
    let row = Layout::default()
        .direction(Direction::Vertical)
        .constraints([
            Constraint::Length(3),    // header
            Constraint::Length(13),   // registers / instruction / uart
            Constraint::Min(3),       // memory
            Constraint::Length(2),    // events / modal line
            Constraint::Length(2),    // footer
        ])
        .split(area);

    render_header(frame, row[0], app);
    render_top(frame, row[1], app);
    render_memory(frame, row[2], app);
    render_events(frame, row[3], app);
    render_footer(frame, row[4], app);
}

fn render_header(frame: &mut ratatui::Frame, area: Rect, app: &App) {
    let st = app.state();
    let dbg = app.debug();
    let state_name = FSM_STATES.get(dbg.fsm_state as usize).copied().unwrap_or("?");
    let file = app.session.file.as_ref().and_then(|p| p.file_name())
        .and_then(|n| n.to_str()).unwrap_or("(no program)").to_string();

    let mut spans = vec![
        Span::styled(" MOS 6502 DEBUGGER ", accent_bold()),
        Span::styled("│ ", dim()),
        Span::styled(file, Style::default().fg(TEXT)),
        Span::styled(" │ ", dim()),
        Span::styled(format!("FSM {state_name} "), accent()),
        Span::styled(" │ ", dim()),
    ];
    if app.running() {
        spans.push(Span::styled("▶ RUN ", Style::default().fg(ACCENT2).add_modifier(Modifier::BOLD)));
    } else {
        spans.push(Span::styled("■ PAUSED ", dim()));
    }
    spans.push(Span::styled(" │ ", dim()));
    spans.push(Span::styled(format!("cyc {:>8}", st.cycle_count), dim()));

    let text = Text::from(Line::from(spans));
    let block = Block::default()
        .borders(Borders::BOTTOM)
        .border_style(Style::default().fg(BORDER))
        .style(Style::default().bg(BG));
    frame.render_widget(Paragraph::new(text).alignment(Alignment::Left).block(block), area);
}

fn render_top(frame: &mut ratatui::Frame, area: Rect, app: &App) {
    let cols = Layout::default()
        .direction(Direction::Horizontal)
        .constraints([
            Constraint::Length(30),   // registers
            Constraint::Min(12),      // instruction + listing
            Constraint::Length(34),   // uart
        ])
        .split(area);

    render_registers(frame, cols[0], app);
    render_instruction(frame, cols[1], app);
    render_uart(frame, cols[2], app);
}

fn render_registers(frame: &mut ratatui::Frame, area: Rect, app: &App) {
    let st = app.state();
    let flags = [
        ("N", st.p & 0x80 != 0),
        ("V", st.p & 0x40 != 0),
        ("B", st.p & 0x10 != 0),
        ("D", st.p & 0x08 != 0),
        ("I", st.p & 0x04 != 0),
        ("Z", st.p & 0x02 != 0),
        ("C", st.p & 0x01 != 0),
    ];

    let reg_line = |label: &str, value: String| -> Line<'static> {
        Line::from(vec![
            Span::styled(format!(" {label:>2} "), dim()),
            Span::styled(value, accent()),
        ])
    };

    let mut lines = vec![
        reg_line("PC", format!("${:04X}", st.pc)),
        reg_line("A", format!("${:02X}  ({:3})", st.a, st.a)),
        reg_line("X", format!("${:02X}  ({:3})", st.x, st.x)),
        reg_line("Y", format!("${:02X}  ({:3})", st.y, st.y)),
        reg_line("SP", format!("${:02X}", st.sp)),
        reg_line("P", format!("${:02X}", st.p)),
        Line::from(""),
        Line::from(""),
    ];

    let mut flag_spans = vec![Span::styled(" FLAGS ", dim())];
    for (i, (name, set)) in flags.iter().enumerate() {
        if i > 0 { flag_spans.push(Span::raw(" ")); }
        if *set {
            flag_spans.push(Span::styled(format!("{name}"), Style::default().fg(Color::Black).bg(AMBER).add_modifier(Modifier::BOLD)));
        } else {
            flag_spans.push(Span::styled(format!("{name}"), dim()));
        }
    }
    lines.push(Line::from(flag_spans));

    let u_set = st.p & 0x20 != 0;
    lines.push(Line::from(vec![
        Span::styled(" U ", dim()),
        Span::styled(if u_set { "set" } else { "-" }, Style::default().fg(if u_set { AMBER } else { DIM })),
        Span::styled("  (model ext.)", dim()),
    ]));

    let text = Text::from(lines);
    frame.render_widget(
        Paragraph::new(text).block(bordered("REGISTERS")).style(base_text()),
        area,
    );
}

fn render_instruction(frame: &mut ratatui::Frame, area: Rect, app: &App) {
    let dbg = app.debug();
    let state_name = FSM_STATES.get(dbg.fsm_state as usize).copied().unwrap_or("?");
    let inst = app.current_instruction();

    let mut lines = vec![
        Line::from(vec![
            Span::styled(" FSM ", dim()),
            Span::styled(state_name, accent()),
            Span::styled("   ", dim()),
            Span::styled(format!("cyc {:>8}", app.state().cycle_count), dim()),
        ]),
        Line::from(""),
    ];

    match &inst {
        Some(i) => {
            let inst_style = if i.is_known() { amber_bold() } else { Style::default().fg(RED).add_modifier(Modifier::BOLD) };
            lines.push(Line::from(vec![
                Span::styled(format!(" ${:04X}  ", i.addr), dim()),
                Span::styled(i.text.clone(), inst_style),
                Span::styled(format!("   {}", hex_dump(&i.bytes)), dim()),
            ]));
            lines.push(Line::from(""));
            let rows = app.listing(6);
            for (idx, row) in rows.iter().enumerate() {
                let is_current = idx == 0;
                let prefix = if is_current { "▶" } else { " " };
                let style = if is_current { accent() }
                    else if !row.is_known() { Style::default().fg(RED) }
                    else { Style::default().fg(TEXT) };
                lines.push(Line::from(vec![
                    Span::styled(format!(" {prefix} "), dim()),
                    Span::styled(format!("${:04X}  ", row.addr), dim()),
                    Span::styled(row.text.clone(), style),
                ]));
            }
        }
        None => lines.push(Line::from(Span::styled(" (vector fetch)", dim()))),
    }

    let text = Text::from(lines);
    frame.render_widget(
        Paragraph::new(text).block(bordered("INSTRUCTION")).style(base_text()),
        area,
    );
}

fn hex_dump(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02X}")).collect::<Vec<_>>().join(" ")
}

fn render_uart(frame: &mut ratatui::Frame, area: Rect, app: &App) {
    let tx_total = app.session.tx_total;
    let history = &app.session.tx_history;
    let cap = 56;
    let start = history.len().saturating_sub(cap);
    let mut s = String::new();
    for &b in &history[start..] {
        if b.is_ascii_graphic() || b == b' ' {
            s.push(b as char);
        } else {
            s.push_str(&format!("\\x{b:02X}"));
        }
    }

    let lines = vec![
        Line::from(vec![
            Span::styled(" TX  ", dim()),
            if history.is_empty() {
                Span::styled("(no output yet)", dim())
            } else {
                Span::styled(s, Style::default().fg(ACCENT2))
            },
        ]),
        Line::from(Span::styled(format!(" total {tx_total} B"), dim())),
        Line::from(""),
        Line::from(vec![
            Span::styled(" RX  ", dim()),
            Span::styled("(press t to inject bytes)", dim()),
        ]),
    ];

    let text = Text::from(lines);
    frame.render_widget(
        Paragraph::new(text).block(bordered("UART")).style(base_text()),
        area,
    );
}

fn render_memory(frame: &mut ratatui::Frame, area: Rect, app: &App) {
    // memory area minus border; each row is 33 columns wide (addr + 16 bytes)
    let rows_target = area.height.saturating_sub(2) as usize;
    let pc = app.effective_pc();
    let cursor = app.session.cursor;
    let inst_start = app.current_instruction().map(|i| i.addr);
    let inst_len = app.current_instruction().map(|i| i.length as u16).unwrap_or(0);
    let follow = app.follow;

    let rows = app.memory_view(rows_target.max(1));

    let mut lines: Vec<Line<'static>> = Vec::new();
    for (addr, bytes) in &rows {
        let mut spans = vec![Span::styled(format!(" ${addr:04X}  "), dim())];
        for (i, &b) in bytes.iter().enumerate() {
            let a = addr.wrapping_add(i as u16);
            let in_stack = (0x0100..=0x01FF).contains(&a);
            let in_prog = app.session.in_program_region(a);
            let is_pc = a == pc;
            let is_cursor = a == cursor;
            let in_inst = inst_start.map(|s| a >= s && a < s + inst_len).unwrap_or(false);

            let style = if is_cursor {
                Style::default().fg(Color::Black).bg(ACCENT).add_modifier(Modifier::BOLD)
            } else if is_pc {
                Style::default().fg(Color::Black).bg(AMBER).add_modifier(Modifier::BOLD)
            } else if in_inst {
                Style::default().fg(Color::Black).bg(CYAN_BG)
            } else if in_prog {
                Style::default().fg(TEXT).bg(PROG_BG)
            } else if in_stack {
                Style::default().fg(Color::Rgb(0x9c, 0xc8, 0xe8))
            } else {
                Style::default().fg(TEXT)
            };
            spans.push(Span::styled(format!("{b:02X}"), style));
            spans.push(Span::raw(" "));
        }
        lines.push(Line::from(spans));
    }

    let title = if follow {
        "MEMORY (following PC)".to_string()
    } else {
        let from = rows.first().map(|(a, _)| *a).unwrap_or(0);
        format!("MEMORY (from ${from:04X}, j/k scrolls)")
    };
    let legend = format!(" PC=${pc:04X}  cursor=${cursor:04X}");
    let block = bordered(&title).title(Span::styled(legend, dim()));

    let text = Text::from(lines);
    frame.render_widget(Paragraph::new(text).block(block).style(base_text()), area);
}

fn render_events(frame: &mut ratatui::Frame, area: Rect, app: &App) {
    let modal_line = match &app.mode {
        Mode::Normal => None,
        Mode::Edit { input } => Some(Line::from(vec![
            Span::styled(format!(" EDIT ${:04X}  ", app.session.cursor), accent_bold()),
            Span::styled(input.clone(), Style::default().fg(TEXT).add_modifier(Modifier::BOLD)),
            Span::styled("_", accent()),
        ])),
        Mode::Load { input } => Some(Line::from(vec![
            Span::styled(" LOAD  ", accent_bold()),
            Span::styled(input.clone(), Style::default().fg(TEXT).add_modifier(Modifier::BOLD)),
            Span::styled("_", accent()),
        ])),
        Mode::Memory { input } => Some(Line::from(vec![
            Span::styled(" MEM  ", accent_bold()),
            Span::styled(input.clone(), Style::default().fg(TEXT).add_modifier(Modifier::BOLD)),
            Span::styled("_", accent()),
        ])),
        Mode::Rx { input } => Some(Line::from(vec![
            Span::styled(" RX    ", accent_bold()),
            Span::styled(input.clone(), Style::default().fg(ACCENT2).add_modifier(Modifier::BOLD)),
            Span::styled("_", accent()),
        ])),
    };

    let spans = if let Some(line) = modal_line {
        // reuse the modal line directly as the events row
        let text = Text::from(vec![line]);
        let block = Block::default()
            .borders(Borders::BOTTOM)
            .border_style(Style::default().fg(BORDER))
            .style(Style::default().bg(PANEL_BG));
        frame.render_widget(Paragraph::new(text).block(block).style(base_text()), area);
        return;
    } else {
        let last = app.session.log.back().cloned().unwrap_or_else(|| "(no events yet)".to_string());
        let err = app.last_error.as_ref().cloned();
        let mut spans = Vec::new();
        spans.push(Span::styled(" $ ", accent()));
        spans.push(Span::styled(last, dim()));
        if let Some(e) = err {
            spans.push(Span::styled("   ⚠ ", dim()));
            spans.push(Span::styled(e, Style::default().fg(RED).add_modifier(Modifier::BOLD)));
        }
        spans
    };

    let text = Text::from(Line::from(spans));
    let block = Block::default()
        .borders(Borders::BOTTOM)
        .border_style(Style::default().fg(BORDER))
        .style(Style::default().bg(PANEL_BG));
    frame.render_widget(Paragraph::new(text).block(block).style(base_text()), area);
}

/// Key hints shown in the footer, in priority order. Normal mode gets the
/// full command list (most useful first); the modal modes get only their
/// own bindings. Width-aware: anything that doesn't fit the terminal is
/// dropped, so the bar is never truncated mid-key.
pub fn footer_hints(mode: &Mode) -> Vec<(&'static str, &'static str)> {
    match mode {
        Mode::Normal => vec![
            ("space", "Step"),
            ("i", "Insn"),
            ("f5", "Run"),
            ("+/-", "Speed"),
            ("esc", "Pause"),
            ("j/k", "Scroll"),
            ("h/→", "Cursor"),
            ("f", "Follow"),
            ("m", "Mem"),
            ("e", "Edit"),
            ("t", "RX"),
            ("l", "Load"),
            ("r", "Reset"),
            ("q", "Quit"),
        ],
        Mode::Edit { .. } => vec![("Enter", "Write"), ("Esc", "Cancel"), ("Bksp", "Delete")],
        Mode::Load { .. } => vec![("Enter", "Load"), ("Esc", "Cancel"), ("Bksp", "Delete")],
        Mode::Rx { .. } => vec![("Enter", "Inject"), ("Esc", "Cancel"), ("Bksp", "Delete")],
        Mode::Memory { .. } => vec![("Enter", "Go"), ("Esc", "Cancel"), ("Bksp", "Delete")],
    }
}

fn render_footer(frame: &mut ratatui::Frame, area: Rect, app: &App) {
    let hints = footer_hints(&app.mode);
    let key_style = Style::default().fg(ACCENT).bg(Color::Rgb(0x1a, 0x1a, 0x24));
    let mode_label = format!("  ┄ {} ┄", app.mode_name());
    let mode_width: usize = mode_label.chars().count();
    // Text area width: the block draws its own top border, so the Paragraph
    // has `area.width` columns and 1 content row.
    let available = (area.width as usize).saturating_sub(mode_width + 1);

    let mut spans: Vec<Span<'static>> = Vec::new();
    let mut used = 0usize;
    for (i, (key, label)) in hints.iter().enumerate() {
        // "[key]" + " label" + two trailing spaces (+ separator before item)
        let item_width = 2 + key.chars().count() + 1 + label.chars().count() + 2;
        let sep = if i > 0 { 1 } else { 0 };
        if used + sep + item_width > available {
            break;
        }
        if i > 0 {
            spans.push(Span::styled(" ", dim()));
            used += 1;
        }
        spans.push(Span::styled(format!("[{key}]"), key_style));
        spans.push(Span::styled(format!(" {label}  "), dim()));
        used += item_width;
    }
    spans.push(Span::raw(mode_label));

    let block = Block::default()
        .borders(Borders::TOP)
        .border_style(Style::default().fg(BORDER))
        .style(Style::default().bg(PANEL_BG));
    frame.render_widget(Paragraph::new(Text::from(Line::from(spans))).style(base_text()).block(block), area);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn footer_hints_normal_lists_every_normal_command() {
        let hints = footer_hints(&Mode::Normal);
        let keys: Vec<&str> = hints.iter().map(|(k, _)| *k).collect();
        // every key handled by handle_normal must be hinted
        for expected in ["space", "i", "f5", "+/-", "esc", "j/k", "h/→", "f", "m", "e", "t", "l", "r", "q"] {
            assert!(keys.contains(&expected), "missing footer hint for '{expected}'");
        }
    }

    #[test]
    fn footer_hints_modes_have_their_own_bindings() {
        for (mode, want) in [
            (Mode::Edit { input: String::new() }, "Write"),
            (Mode::Load { input: String::new() }, "Load"),
            (Mode::Rx { input: String::new() }, "Inject"),
            (Mode::Memory { input: String::new() }, "Go"),
        ] {
            let hints = footer_hints(&mode);
            assert_eq!(hints[0].0, "Enter");
            assert_eq!(hints[0].1, want);
            assert_eq!(hints[1].0, "Esc");
            assert!(hints.iter().any(|(k, _)| *k == "Bksp"));
        }
    }
}
