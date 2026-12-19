import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
import { FileKanbanController } from "@dms/js/views/file_kanban_controller.esm";
import { FileKanbanRenderer } from "@dms/js/views/file_kanban_renderer.esm";
import { FileListController } from "@dms/js/views/file_list_controller.esm";
import { FileListRenderer } from "@dms/js/views/file_list_renderer.esm";
import { formatDmsWriteDate, getDirectorySection } from "@tdb_dms_custom/dms_folder_browser";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { useBus, useService } from "@web/core/utils/hooks";
import { useSubEnv } from "@web/owl2/utils";
import { STATIC_ACTIONS_GROUP_NUMBER } from "@web/search/action_menus/action_menus";

class AssignCadDocumentsButton extends Component {
    static template = "plm_project_link.AssignCadDocumentsButton";
    props = useProps({});

    setup() {
        this.searchModel = this.env.searchModel;
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = proxy({ directoryId: false, canAssign: false, opening: false });
        onWillStart(() => this.updateDirectory());
        useBus(this.searchModel, "update", () => this.updateDirectory());
    }

    async updateDirectory() {
        await this.searchModel.sectionsPromise;
        const section = getDirectorySection(this.searchModel);
        const folder = section?.values.get(section.activeValueId);
        const directoryId = folder && !folder.is_recycle_bin ? folder.id : false;
        if (directoryId === this.state.directoryId) {
            return;
        }
        this.state.directoryId = directoryId;
        this.state.canAssign = false;
        if (directoryId) {
            const request = this.assignmentAccessRequest = {};
            const canAssign = await this.orm.call("dms.directory", "has_cad_assignment_access", [[directoryId]]);
            if (this.assignmentAccessRequest === request && this.state.directoryId === directoryId) {
                this.state.canAssign = canAssign;
            }
        }
    }

    async openCadAssignment() {
        await this.updateDirectory();
        const directoryId = this.state.directoryId;
        if (!this.state.canAssign || this.state.opening) {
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
                this.cadFolder = proxy({ directoryId: false, entries: [], canUnassign: false });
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
            this.cadFolder.entries = [];
            this.cadFolder.canUnassign = false;
            const request = this.cadFolderRequest = {};
            if (!directoryId) {
                return;
            }
            const result = await this.cadFolderOrm.call("dms.directory", "get_assigned_cad_documents", [[directoryId]]);
            if (this.cadFolderRequest === request) {
                this.cadFolder.canUnassign = result.can_unassign;
                this.cadFolder.entries = [
                    ...result.documents.map((document) => ({
                        ...document,
                        model: "ir.attachment",
                        formViewId: result.form_view_id,
                        previewUrl: `/web/image/ir.attachment/${document.id}/preview/60x60`,
                    })),
                    ...(result.parts || []).map((part) => ({
                        ...part,
                        model: "product.product",
                        formViewId: result.part_form_view_id,
                        previewUrl: part.preview_document_id
                            ? `/web/image/ir.attachment/${part.preview_document_id}/preview/60x60`
                            : `/web/image/product.product/${part.id}/image_128/60x60`,
                    })),
                ];
            }
        },

        get showNoContentHelper() {
            return !this.cadFolder?.entries.length && super.showNoContentHelper;
        },

        openAssignedCadDocument(document) {
            return this.cadFolderAction.doAction({
                type: "ir.actions.act_window",
                name: document.name,
                res_model: document.model,
                res_id: document.id,
                views: [[document.formViewId, "form"]],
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

const hiddenProjectColumns = new Set([
    "deleted_uid", "deleted_date", "original_directory_id", "human_size", "tag_ids",
]);

patch(FileListRenderer.prototype, {
    formatCadWriteDate: formatDmsWriteDate,

    get canSelectRecord() {
        return super.canSelectRecord && !this.env.plmFolderSelection?.entries.length;
    },

    get canSelectCadEntries() {
        return this.showProjectCadColumns && this.cadFolder?.canUnassign && super.canSelectRecord;
    },

    isCadEntrySelected(entry) {
        return this.env.plmFolderSelection?.entries.some(
            (selected) => selected.model === entry.model && selected.id === entry.id
        );
    },

    toggleCadEntry(entry) {
        const selection = this.env.plmFolderSelection;
        if (!selection || !this.canSelectCadEntries || this.props.list.selection.length || this.props.list.isDomainSelected) {
            return;
        }
        if (selection.directoryId !== this.cadFolder.directoryId) {
            selection.directoryId = this.cadFolder.directoryId;
            selection.entries = [];
        }
        selection.entries = this.isCadEntrySelected(entry)
            ? selection.entries.filter((selected) => selected.model !== entry.model || selected.id !== entry.id)
            : [...selection.entries, entry];
    },

    get showProjectCadColumns() {
        if (!this.showTdbFolderBrowser) {
            return false;
        }
        const section = getDirectorySection(this.env.searchModel);
        let folder = section?.values.get(section.activeValueId);
        if (folder?.is_recycle_bin) {
            return false;
        }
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
        const cadColumn = (name, label, width) => ({
            id: name, name, label, type: "cad_metadata", attrs: { width },
        });
        const typeColumn = columns.find((column) => column.name === "mimetype");
        const remaining = columns.filter(
            (column) => column !== typeColumn && !hiddenProjectColumns.has(column.name)
        ).flatMap((column) => {
            if (column.name !== "name") {
                return [column];
            }
            return [
                cadColumn("cad_preview", _t("3D Preview"), "[95]"),
                { ...column, label: _t("Name") },
                cadColumn("cad_revision", _t("Revision"), "[85]"),
                cadColumn("cad_state", _t("Engineering State"), "[145]"),
                cadColumn("cad_code", _t("Engineering Code"), "[145]"),
                cadColumn("cad_key_holder", _t("Key Holder"), "[105]"),
            ];
        });
        return typeColumn ? [{ ...typeColumn, label: _t("Type") }, ...remaining] : remaining;
    },

    get optionalFieldGroups() {
        const groups = super.optionalFieldGroups;
        if (!this.showProjectCadColumns) {
            return groups;
        }
        return groups.map((group) => ({
            ...group,
            optionalFields: group.optionalFields.filter((field) => !hiddenProjectColumns.has(field.name)),
        })).filter((group) => group.optionalFields.length);
    },

    get displayOptionalFields() {
        return this.showProjectCadColumns ? Boolean(this.optionalFieldGroups.length) : super.displayOptionalFields;
    },

    assignedCadFileType(document) {
        if (document.model === "product.product") {
            return _t("Engineering Part");
        }
        const extension = /\.([^./\\]+)$/.exec(document.name)?.[1]?.toUpperCase();
        return cadFileTypes[extension] || extension || "CAD";
    },

    get assignedCadDocumentsSorted() {
        const documents = [...(this.cadFolder?.entries || [])];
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
            return this.env.searchModel?.globalContext?.tdb_dms_folder_browser;
        },
    });
}

patch(FileListController.prototype, {
    setup() {
        super.setup();
        this.plmFolderSelection = proxy({ directoryId: false, entries: [] });
        useSubEnv({ plmFolderSelection: this.plmFolderSelection });
        if (this.showAssignCadDocumentsButton) {
            const searchModel = this.env.searchModel;
            useBus(searchModel, "update", async () => {
                await searchModel.sectionsPromise;
                const section = getDirectorySection(searchModel);
                if (section?.activeValueId !== this.plmFolderSelection.directoryId
                        && this.plmFolderSelection.entries.length) {
                    this.clearPlmFolderSelection();
                }
            });
        }
    },

    get hasSelectedRecords() {
        return this.plmFolderSelection?.entries.length || super.hasSelectedRecords;
    },

    clearPlmFolderSelection() {
        this.plmFolderSelection.entries = [];
    },

    get plmFolderSelectionLabel() {
        return _t("%s selected", this.plmFolderSelection.entries.length);
    },

    get actionMenuItems() {
        if (!this.plmFolderSelection?.entries.length) {
            return super.actionMenuItems;
        }
        return {
            action: [{
                key: "delete",
                description: _t("Delete"),
                icon: "delete",
                iconClass: "oi-filled",
                class: "text-danger",
                groupNumber: STATIC_ACTIONS_GROUP_NUMBER,
                callback: () => this.onUnassignSelectedCadEntries(),
            }],
        };
    },

    onUnassignSelectedCadEntries() {
        const selection = this.plmFolderSelection;
        if (!selection?.entries.length) {
            return;
        }
        const { directoryId, entries } = selection;
        this.dialogService.add(ConfirmationDialog, {
            title: _t("Remove from Project Folder"),
            body: _t("Remove the selected items from this folder? The original PLM records and their files are kept."),
            confirmLabel: _t("Remove"),
            confirm: async () => {
                await this.orm.call("dms.directory", "unassign_cad_entries", [
                    [directoryId],
                    entries.filter((entry) => entry.model === "ir.attachment").map((entry) => entry.id),
                    entries.filter((entry) => entry.model === "product.product").map((entry) => entry.id),
                ]);
                if (selection.directoryId === directoryId) {
                    this.clearPlmFolderSelection();
                    this.env.searchModel.trigger("dms-cad-assigned");
                }
            },
        });
    },
});
