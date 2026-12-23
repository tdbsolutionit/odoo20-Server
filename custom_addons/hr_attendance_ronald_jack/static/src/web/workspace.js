/** @odoo-module **/
import { Component, onWillStart, onWillUnmount, proxy } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class D2000Workspace extends Component {
    static template = "hr_attendance_ronald_jack.Workspace";
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        const today = new Date(Date.now() + 7 * 3600000).toISOString().slice(0, 10);
        this.state = proxy({ tab: "overview", query: "", data: {}, busy: false, sectionRows: [],
            reportRows: [], start: today.slice(0, 8) + "01", end: today, employeeQuery: "" });
        onWillStart(async () => {
            await this.load();
            this.timer = setInterval(() => this.refresh().catch(() => {}), 30000);
        });
        onWillUnmount(() => clearInterval(this.timer));
    }
    async load() {
        this.state.data = await this.orm.call("tdb.d2000.portal", "web_data", []);
    }
    get tabs() {
        return [
            ["overview", "Tổng quan", "fa-th-large"],
            ["people", "Nhân viên", "fa-users"],
            ["logs", "Lượt chấm", "fa-clock-o"],
            ["days", "Duyệt bảng công", "fa-calendar-check-o"],
            ...(this.state.data.manager || this.state.data.admin ? [["reports", "Báo cáo", "fa-bar-chart"]] : []),
            ...(this.state.data.admin ? [["settings", "Cài đặt máy", "fa-cog"]] : []),
        ];
    }
    get title() {
        return this.tabs.find(t => t[0] === this.state.tab)?.[1] || "Tổng quan";
    }
    get counts() {
        const rows = this.state.data.mappings || [];
        return { present: rows.filter(r => r.present).length, linked: rows.filter(r => r.employee_id).length };
    }
    get rows() {
        const q = this.state.query.toLocaleLowerCase().trim();
        return (this.state.data.mappings || []).filter(r =>
            [r.code, r.device_name, r.employee_id && r.employee_id[1]].join(" ").toLocaleLowerCase().includes(q)
        );
    }
    get columns() {
        return this.state.tab === "logs"
            ? [["code","Mã"],["device_name","Tên trên máy"],["local","Giờ Việt Nam"],["status","Status"],["punch","Punch"]]
            : [["day","Ngày"],["device_name","Tên trên máy"],["employee_id","Nhân viên"],["first","Đầu ngày"],["last","Cuối ngày"],["total","Lượt"],["issue","Cần kiểm tra"]];
    }
    get reportGroups() {
        const groups = new Map();
        const query = this.state.employeeQuery.toLocaleLowerCase().trim();
        for (const r of this.state.reportRows) {
            const [id, name] = r.employee_id;
            if (!name.toLocaleLowerCase().includes(query)) continue;
            if (!groups.has(id)) groups.set(id, {id, name, days: 0, span: 0, rows: []});
            const g = groups.get(id);
            g.days++; g.span += r.span; g.rows.push(r);
        }
        return [...groups.values()].sort((a, b) => a.name.localeCompare(b.name));
    }
    hours(n) { return n.toFixed(2); }
    async report() {
        this.state.reportRows = await this.orm.call("tdb.d2000.portal", "web_report",
            [this.state.start, this.state.end]);
    }
    async refresh() {
        if (this.state.busy) return;
        await this.load();
        if (this.state.tab === "reports") await this.report();
        else if (["logs", "days"].includes(this.state.tab)) {
            const tab = this.state.tab;
            const rows = await this.orm.call("tdb.d2000.portal", "web_section", [tab]);
            if (this.state.tab === tab) this.state.sectionRows = rows;
        }
    }
    cell(value) {
        return Array.isArray(value) ? value[1] : (value === false || value == null ? "—" : value);
    }
    async select(tab) {
        this.state.tab = tab;
        this.state.query = "";
        this.state.sectionRows = [];
        if (tab === "reports") await this.report();
        if (["logs", "days"].includes(tab)) {
            this.state.busy = true;
            try {
                const rows = await this.orm.call("tdb.d2000.portal", "web_section", [tab]);
                if (this.state.tab === tab) this.state.sectionRows = rows;
            } finally { this.state.busy = false; }
        }
    }
    open(key) {
        const ids = { people: "act_mapping", logs: "act_log", days: "act_day",
            reports: "reports", settings: "open_controls" };
        return this.action.doAction("hr_attendance_ronald_jack." + ids[key], {
            onClose: () => this.load(),
        });
    }
    purge() {
        return this.action.doAction("hr_attendance_ronald_jack.purge_action", {onClose: () => this.load()});
    }
    async sync(section) {
        if (!window.confirm(section === "users" ? "Tải lại danh sách từ D2000?" : "Tải lượt chấm từ D2000 vào Odoo?")) return;
        this.state.busy = true;
        try {
            await this.orm.call("tdb.d2000.portal", "web_sync", [section]);
            await this.load();
            this.notification.add("Đã tải dữ liệu D2000.", {type: "success"});
        } finally {
            this.state.busy = false;
        }
    }
}
registry.category("actions").add("tdb_d2000_workspace", D2000Workspace);
