import { Component, proxy, signal, t, useProps } from "@odoo/owl";
import { FileKanbanRenderer } from "@dms/js/views/file_kanban_renderer.esm";
import { FileListRenderer } from "@dms/js/views/file_list_renderer.esm";
import { browser } from "@web/core/browser/browser";
import { deserializeDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { useBus, useService } from "@web/core/utils/hooks";
import { render } from "@web/owl2/utils";
import { SearchModel } from "@web/search/search_model";
import { formatDateTime } from "@web/views/fields/formatters";

function isFolderBrowser(searchModel) {
    return searchModel?.globalContext?.tdb_dms_folder_browser
        && ["kanban", "list"].includes(searchModel.env.config.viewType);
}

export function getDirectorySection(searchModel) {
    return searchModel.getSections(
        (section) => section.type === "category" && section.fieldName === "directory_id"
    )[0];
}

export function formatDmsWriteDate(value) {
    return value ? formatDateTime(deserializeDateTime(value)) : "";
}

class FolderBrowser extends Component {
    static template = "tdb_dms_custom.FolderBrowser";
    props = useProps({
        searchModel: t.object(),
        pathOnly: t.boolean().optional(),
        columnCount: t.number().optional(),
        columns: t.array().optional(),
        hasSelectors: t.boolean().optional(),
        orderBy: t.array().optional(),
    });

    get trailingColumnCount() {
        return this.props.columnCount - this.props.columns.length - (this.props.hasSelectors ? 1 : 0);
    }

    formatFolderWriteDate(folder) {
        return formatDmsWriteDate(folder.write_date);
    }

    compareByCurrentSort(left, right, field, leftValue = left[field], rightValue = right[field]) {
        const order = this.props.orderBy?.[0];
        if (!order || order.name !== field) {
            return 0;
        }
        const comparison = field === "write_date"
            ? String(leftValue || "").localeCompare(String(rightValue || ""))
            : String(leftValue || "").localeCompare(String(rightValue || ""), undefined, { numeric: true, sensitivity: "base" });
        return order.asc ? comparison : -comparison;
    }

    setup() {
        this.action = useService("action");
        useBus(this.props.searchModel, "update", async () => {
            await this.props.searchModel.sectionsPromise;
            render(this);
        });
    }

    get section() {
        return getDirectorySection(this.props.searchModel);
    }

    get folders() {
        const section = this.section;
        const selected = section?.values.get(section.activeValueId);
        const ids = selected?.childrenIds ?? section?.rootIds ?? [];
        return ids.filter(Boolean).map((id) => section.values.get(id)).sort((left, right) => {
            const order = this.props.orderBy?.[0];
            const field = order?.name;
            const nameOrder = field === "write_date"
                ? this.compareByCurrentSort(left, right, field, left.write_date, right.write_date)
                : field === "mimetype"
                    ? this.compareByCurrentSort(left, right, field, "ThÆ° má»¥c", "ThÆ° má»¥c")
                    : this.compareByCurrentSort(left, right, "name", left.display_name, right.display_name);
            return nameOrder || left.id - right.id;
        });
    }

    get ancestors() {
        const section = this.section;
        const path = [];
        const visited = new Set();
        let id = section?.activeValueId;
        while (id && !visited.has(id)) {
            const folder = section.values.get(id);
            if (!folder) {
                break;
            }
            visited.add(id);
            path.push(folder);
            id = folder.parentId;
        }
        return path.reverse();
    }

    get projectFolder() {
        const searchModel = this.props.searchModel;
        if (searchModel.env.config.viewType !== "list") {
            return;
        }
        return this.ancestors.findLast((folder) => folder.is_project_folder);
    }

    openFolder(id) {
        this.props.searchModel.toggleCategoryValue(this.section.id, id);
    }

    openFolderSettings(id) {
        const searchModel = this.props.searchModel;
        return this.action.doAction({
            type: "ir.actions.act_window",
            name: _t("Thông tin thư mục"),
            res_model: "dms.directory",
            res_id: id,
            views: [[false, "form"]],
            target: "new",
        }, {
            onClose: async () => {
                searchModel.searchPanelInfo.shouldReload = true;
                await searchModel._notify();
            },
        });
    }
}

class ProjectFolderTree extends FolderBrowser {
    static template = "tdb_dms_custom.ProjectFolderTree";
    panel = signal.ref();

    setup() {
        super.setup();
        this.collapsed = proxy({});
        const width = Number(browser.localStorage.getItem("tdb_dms_project_tree_width"));
        this.panelSize = proxy({ width: Number.isFinite(width) && width > 0 ? width : 0 });
    }

    get maxPanelWidth() {
        return Math.max(144, Math.floor(window.innerWidth / 2));
    }

    get panelWidth() {
        const defaultWidth = 200;
        return Math.min(this.maxPanelWidth, this.panelSize.width || defaultWidth);
    }

    resizePanel(width) {
        this.panelSize.width = Math.max(144, Math.min(this.maxPanelWidth, Math.round(width)));
    }

    startPanelResize(event) {
        if (event.button !== 0 || this.resizeDrag) {
            return;
        }
        const panel = this.panel();
        event.preventDefault();
        event.currentTarget.setPointerCapture(event.pointerId);
        this.resizeDrag = {
            pointerId: event.pointerId,
            x: event.clientX,
            width: panel.getBoundingClientRect().width,
            direction: getComputedStyle(panel).direction === "rtl" ? -1 : 1,
        };
    }

    movePanelResize(event) {
        const drag = this.resizeDrag;
        if (drag?.pointerId === event.pointerId) {
            this.resizePanel(drag.width + (event.clientX - drag.x) * drag.direction);
        }
    }

    stopPanelResize(event) {
        if (this.resizeDrag?.pointerId === event.pointerId) {
            this.resizeDrag = null;
            this.savePanelWidth();
        }
    }

    resizePanelWithKeyboard(event) {
        if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
            return;
        }
        event.preventDefault();
        const panel = this.panel();
        const direction = getComputedStyle(panel).direction === "rtl" ? -1 : 1;
        const step = event.key === "ArrowRight" ? 16 : -16;
        this.resizePanel(panel.getBoundingClientRect().width + step * direction);
        this.savePanelWidth();
    }

    savePanelWidth() {
        if (this.panelSize.width) {
            browser.localStorage.setItem("tdb_dms_project_tree_width", this.panelSize.width);
        }
    }

    get visibleFolders() {
        const root = this.projectFolder;
        const folders = [];
        if (root) {
            const values = this.section.values;
            const addFolder = (folder, ancestorLines, isLast) => {
                const children = folder.childrenIds.map((id) => values.get(id)).filter(Boolean).sort((left, right) => {
                    const order = this.props.orderBy?.[0];
                    const field = order?.name;
                    const nameOrder = field === "write_date"
                        ? this.compareByCurrentSort(left, right, field, left.write_date, right.write_date)
                        : field === "mimetype"
                            ? this.compareByCurrentSort(left, right, field, "ThÆ° má»¥c", "ThÆ° má»¥c")
                            : this.compareByCurrentSort(left, right, "name", left.display_name, right.display_name);
                    return nameOrder || left.id - right.id;
                });
                folders.push({
                    id: folder.id,
                    name: folder.display_name,
                    ancestorLines,
                    isLast,
                    hasChildren: children.length > 0,
                });
                if (!this.collapsed[folder.id]) {
                    const childLines = isLast === undefined ? [] : [...ancestorLines, !isLast];
                    children.forEach((child, index) => {
                        addFolder(child, childLines, index === children.length - 1);
                    });
                }
            };
            addFolder(root, []);
        }
        return folders;
    }

    toggleBranch(folder) {
        this.collapsed[folder.id] = !this.collapsed[folder.id];
    }
}

patch(SearchModel.prototype, {
    _getCategoryDomain(excludedCategoryId) {
        const domain = super._getCategoryDomain(excludedCategoryId);
        if (isFolderBrowser(this)) {
            return domain.map(([field, operator, value]) =>
                [field, field === "directory_id" ? "=" : operator, value]
            );
        }
        return domain;
    },
});

patch(FileListRenderer, {
    components: { ...FileListRenderer.components, TdbProjectFolderTree: ProjectFolderTree },
});

patch(FileListRenderer.prototype, {
    onClickSortColumn(column) {
        if (this.preventReorder) {
            this.preventReorder = false;
            return;
        }
        if (this.editedRecord() || this.props.list.model.useSampleModel || !this.isSortable(column)) {
            return;
        }
        this.props.list.sortBy(column.name).then(() => render(this));
    },
});

for (const Renderer of [FileKanbanRenderer, FileListRenderer]) {
    patch(Renderer, { components: { ...Renderer.components, TdbFolderBrowser: FolderBrowser } });
    patch(Renderer.prototype, {
        get showTdbFolderBrowser() {
            return isFolderBrowser(this.env.searchModel);
        },
        get showNoContentHelper() {
            if (this.showTdbFolderBrowser) {
                const section = getDirectorySection(this.env.searchModel);
                const folder = section?.values.get(section.activeValueId);
                if ((folder?.childrenIds ?? section?.rootIds ?? []).some(Boolean)) {
                    return false;
                }
            }
            return super.showNoContentHelper;
        },
    });
}
