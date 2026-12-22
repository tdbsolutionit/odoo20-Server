import { onMounted, onWillDestroy } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { ListController } from "@web/views/list/list_controller";
import { listView } from "@web/views/list/list_view";

// Only refresh read-only D2000 views. Poll Odoo, never the terminal.
class DeviceList extends ListController {
    setup() {
        super.setup();
        let timer;
        let busy = false;
        onMounted(() => {
            timer = setInterval(async () => {
                const root = this.model.root;
                if (busy || document.hidden || !navigator.onLine || !root || root.selection.length || root.offset) {
                    return;
                }
                busy = true;
                try {
                    await root.load();
                } catch {
                    // Keep the last successful list until the next refresh.
                } finally {
                    busy = false;
                }
            }, 5000);
        });
        onWillDestroy(() => clearInterval(timer));
    }
}
registry.category("views").add("d2000_live", { ...listView, Controller: DeviceList });
