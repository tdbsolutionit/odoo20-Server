import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
import { FileKanbanController } from "@dms/js/views/file_kanban_controller.esm";
import { FileKanbanRenderer } from "@dms/js/views/file_kanban_renderer.esm";
import { FileListController } from "@dms/js/views/file_list_controller.esm";
import { FileListRenderer } from "@dms/js/views/file_list_renderer.esm";
import { formatDmsWriteDate, getDirectorySection } from "@tdb_dms_custom/dms_folder_browser";
import { user } from "@web/core/user";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { useBus, useService } from "@web/core/utils/hooks";

class AssignCadDocumentsButton extends Component {
    static template = "plm_project_link.AssignCadDocumentsButton";
    props = useProps({});

    setup() {
        this.searchModel = this.env.searchModel;
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = proxy({ directoryId: false, opening: false });
        onWillStart(() => this.updateDirectory());
        useBus(this.searchModel, "update", () => this.updateDirectory());
    }

    async updateDirectory() {
        await this.searchModel.sectionsPromise;
        const section = getDirectorySection(this.searchModel);
        const folder = section?.values.get(section.activeValueId);
        this.state.directoryId = folder && !folder.is_recycle_bin ? folder.id : false;
    }

    async openCadAssignment() {
        await this.updateDirectory();
        const directoryId = this.state.directoryId;
        if (!directoryId || this.state.opening) {
            return;
        }
        this.state.opening = true;
        try {
            const action = await this.orm.call("dms.directory", "action_assign_cad_documents", [[directoryId]]);
            await this.action.doAction(action, {
                onClose: (info) => {
                    if (info?.cad_documents_assigned) {
                        this.searchModel.trigger("dms-cad-assigned");
                    }
                },
            });
        } finally {
            this.state.opening = false;
        }
    }
}

for (const Renderer of [FileListRenderer, FileKanbanRenderer]) {
    patch(Renderer.prototype, {
        setup() {
            super.setup();
            if (this.showTdbFolderBrowser) {
                this.cadFolder = proxy({ directoryId: false, documents: [], formViewId: false });
                this.cadFolderOrm = useService("orm");
                this.cadFolderAction = useService("action");
                const searchModel = this.env.searchModel;
                onWillStart(() => this.loadAssignedCadDocuments());
                useBus(searchModel, "update", () => this.loadAssignedCadDocuments());
                useBus(searchModel, "dms-cad-assigned", () => this.loadAssignedCadDocuments(true));
            }
        },

        async loadAssignedCadDocuments(refresh = false) {
            await this.env.searchModel.sectionsPromise;
            const section = getDirectorySection(this.env.searchModel);
            const folder = section?.values.get(section.activeValueId);
            const directoryId = folder && !folder.is_recycle_bin ? folder.id : false;
            if (!refresh && directoryId === this.cadFolder.directoryId) {
                return;
            }
            this.cadFolder.directoryId = directoryId;
            this.cadFolder.documents = [];
            const request = this.cadFolderRequest = {};
            if (!directoryId) {
                return;
            }
            const result = await this.cadFolderOrm.call("dms.directory", "get_assigned_cad_documents", [[directoryId]]);
            if (this.cadFolderRequest === request) {
                this.cadFolder.documents = result.documents;
                this.cadFolder.formViewId = result.form_view_id;
            }
        },

        get showNoContentHelper() {
            return !this.cadFolder?.documents.length && super.showNoContentHelper;
        },

        openAssignedCadDocument(document) {
            return this.cadFolderAction.doAction({
                type: "ir.actions.act_window",
                name: document.name,
                res_model: "ir.attachment",
                res_id: document.id,
                views: [[this.cadFolder.formViewId, "form"]],
                target: "current",
            });
        },
    });
}

const cadFileTypes = {
    SLDPRT: "SolidWorks Part",
    SLDASM: "SolidWorks Assembly",
    SLDDRW: "SolidWorks Drawing",
};

patch(FileListRenderer.prototype, {
    formatCadWriteDate: formatDmsWriteDate,

    get showProjectCadColumns() {
        if (!this.showTdbFolderBrowser) {
            return false;
        }
        const section = getDirectorySection(this.env.searchModel);
        let folder = section?.values.get(section.activeValueId);
        const visited = new Set();
        while (folder && !visited.has(folder.id)) {
            if (folder.is_project_folder) {
                return true;
            }
            visited.add(folder.id);
            folder = section.values.get(folder.parentId);
        }
        return false;
    },

    getActiveColumns() {
        const columns = super.getActiveColumns();
        if (!this.showProjectCadColumns) {
            return columns;
        }
        const cadColumn = (name, label) => ({ id: name, name, label, type: "cad_metadata" });
        const typeColumn = columns.find((column) => column.name === "mimetype");
        const remaining = columns.filter((column) => column !== typeColumn).flatMap((column) => {
            if (column.name !== "name") {
                return [column];
            }
            return [
                cadColumn("cad_preview", _t("3D Preview")),
                { ...column, label: _t("Document Name") },
                cadColumn("cad_revision", _t("Revision")),
                cadColumn("cad_state", _t("Engineering State")),
                cadColumn("cad_code", _t("Engineering Code")),
                cadColumn("cad_key_holder", _t("Key Holder")),
            ];
        });
        return typeColumn ? [{ ...typeColumn, label: _t("Document Type") }, ...remaining] : remaining;
    },

    assignedCadFileType(document) {
        const extension = /\.([^./\\]+)$/.exec(document.name)?.[1]?.toUpperCase();
        return cadFileTypes[extension] || extension || "CAD";
    },

    get assignedCadDocumentsSorted() {
        const documents = [...(this.cadFolder?.documents || [])];
        const order = this.props.list?.orderBy?.[0];
        if (!order || !["name", "write_date", "mimetype"].includes(order.name)) {
            return documents;
        }
        const value = (document) => {
            if (order.name === "write_date") {
                return document.write_date || "";
            }
            if (order.name === "mimetype") {
                return this.assignedCadFileType(document);
            }
            return document.name || "";
        };
        const direction = order.asc ? 1 : -1;
        return documents.sort((left, right) =>
            direction * String(value(left)).localeCompare(String(value(right)), undefined, {
                numeric: true,
                sensitivity: "base",
            }) || left.id - right.id
        );
    },
});

for (const Controller of [FileListController, FileKanbanController]) {
    patch(Controller, { components: { ...Controller.components, AssignCadDocumentsButton } });
    patch(Controller.prototype, {
        get showAssignCadDocumentsButton() {
            return user.isSystem && this.env.searchModel?.globalContext?.tdb_dms_folder_browser;
        },
    });
}
