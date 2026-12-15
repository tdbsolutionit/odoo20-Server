# -*- coding: utf-8 -*-
# Copyright 2026 TDB Solution Co., Ltd.
"""
Mở rộng model ir.attachment cho phân hệ OdooPLM:
1. Kiến trúc Người giữ Key (Key Holder Architecture):
   - Kỹ sư đầu tiên tạo / check-in tài liệu từ máy trạm sẽ giữ Key độc quyền.
   - Kỹ sư giữ Key sau khi Check-in vẫn tiếp tục giữ Key độc quyền của tài liệu.
   - Mọi kỹ sư đều được quyền Check-out tải file về máy trạm phục vụ thiết kế, tham chiếu.
   - Duy nhất kỹ sư giữ Key mới được quyền Check-in cập nhật file lên máy chủ.
   - Kỹ sư khác chỉ được Check-in khi Kỹ sư giữ Key tự nguyện Bàn giao / Nhả Key hoặc Sếp Force Unlock.
2. Lịch sử phiên bản tệp (File History - Task T4):
   - Tự động lưu 1 snapshot phiên bản duy nhất (v1, v2,...) khi Check-in (có debounce chống trùng lặp).
   - Tự động khởi tạo phiên bản v1 cho các tài liệu đã có file gốc trên hệ thống.
3. Quản lý quan hệ file tham chiếu Assembly & Where-Used (Task 5).
4. Quản trị vòng đời Access Token 180 ngày cho CAD Client SolidWorks.
5. Chuẩn hóa nhật ký Chatter bằng văn bản ERP thuần (không icon, không bullet, không gạch đầu dòng).
"""
import os
import json
import logging
from markupsafe import Markup
from odoo import models, fields, api, _
from odoo.exceptions import AccessError, UserError, ValidationError
from .plm_cad_open import ASSEMBLY_CHECK_IN, ASSEMBLY_CHECK_IN_CONTEXT

_logger = logging.getLogger(__name__)
_checkin_trace = logging.getLogger(f"{__name__}.checkin_trace")
_COPY_REVISION_RELATIONS = object()
_CAD_COMPONENT_PREVIEW = object()
_PRODUCT_IMAGE_FIELDS = {
    f"{prefix}_{size}"
    for prefix in ("image", "image_variant")
    for size in (1920, 1024, 512, 256, 128)
}


class IrAttachment(models.Model):
    _inherit = "ir.attachment"

    # =========================================================================
    # 1. KIẾN TRÚC NGƯỜI GIỮ KEY (KEY HOLDER ARCHITECTURE)
    # =========================================================================
    key_holder_id = fields.Many2one(
        "res.users",
        string="Key Holder",
        readonly=True,
        index=True,
        tracking=True,
        copy=False,
        help="Engineer currently holding exclusive Check-in rights."
    )
    is_key_holder = fields.Boolean(
        string="Holding Key",
        compute="_compute_is_key_holder",
        store=False
    )
    is_checked_out_by_me = fields.Boolean(
        string="Checked-out by Me",
        compute="_compute_is_checked_out_by_me",
        store=False,
        help="Indicates this document is checked out by current user."
    )
    lock_state = fields.Selection(
        [
            ('unlocked', 'Unlocked'),
            ('locked', 'Locked (Key held)'),
            ('frozen', 'Frozen (Released)'),
        ],
        string="Lock State",
        compute="_compute_lock_state",
        store=False,
        help="Check-out/Lock status of the CAD document."
    )
    locked_user_id = fields.Many2one(
        "res.users",
        string="Checked-out User",
        compute="_compute_lock_state",
        store=False
    )
    locked_hostname = fields.Char(
        string="Workstation",
        compute="_compute_lock_state",
        store=False
    )
    locked_date = fields.Datetime(
        string="Check-out Time",
        compute="_compute_lock_state",
        store=False
    )

    # =========================================================================
    # FIELD-LEVEL TRACKING CHO QUẢN LÝ VÒNG ĐỜI & BẢN VẼ PLM (HT-5)
    # =========================================================================
    engineering_state = fields.Selection(string="Engineering State", tracking=True)
    engineering_revision = fields.Integer(string="Engineering Revision", tracking=True)
    document_type = fields.Selection(string="CAD Document Type", tracking=True)

    # Trường datas tương thích ngược cho Odoo 18 / phân hệ DMS / CAD Client
    datas = fields.Binary(
        string="Attachment (base64)",
        compute="_compute_datas",
        inverse="_inverse_datas",
        store=False,
        help="Backward compatibility field for DMS and CAD Clients accessing attachment.datas"
    )

    def _compute_datas(self):
        for attach in self:
            if attach.raw:
                import base64
                attach.datas = base64.b64encode(bytes(attach.raw)).decode()
            elif attach.db_datas:
                import base64
                attach.datas = base64.b64encode(bytes(attach.db_datas)).decode()
            else:
                attach.datas = False

    def _inverse_datas(self):
        for attach in self:
            if attach.datas:
                import base64
                data = attach.datas
                if isinstance(data, str):
                    try:
                        raw_bytes = base64.b64decode(data)
                    except Exception:
                        raw_bytes = data.encode()
                else:
                    raw_bytes = bytes(data)
                attach.raw = raw_bytes
            else:
                attach.raw = False

    @api.depends_context('uid')
    @api.depends('key_holder_id')
    def _compute_is_key_holder(self):
        for doc in self:
            doc.is_key_holder = (doc.key_holder_id.id == self.env.uid)

    @api.depends_context('uid')
    @api.depends('checkout_ids', 'checkout_ids.userid')
    def _compute_is_checked_out_by_me(self):
        for doc in self:
            doc.is_checked_out_by_me = any(co.userid.id == self.env.uid for co in doc.checkout_ids)

    @api.depends('checkout_ids', 'key_holder_id', 'engineering_state')
    def _compute_lock_state(self):
        """Tính toán trạng thái Check-out / Khóa tài liệu."""
        for doc in self:
            if doc.engineering_state in ('confirmed', 'released', 'obsoleted', 'undermodify'):
                doc.lock_state = 'frozen'
                doc.locked_user_id = False
                doc.locked_hostname = False
                doc.locked_date = False
            elif doc.checkout_ids:
                co = doc.checkout_ids[0]
                doc.lock_state = 'locked'
                doc.locked_user_id = co.userid
                doc.locked_hostname = co.hostname
                doc.locked_date = co.create_date
            else:
                doc.lock_state = 'unlocked'
                doc.locked_user_id = False
                doc.locked_hostname = False
                doc.locked_date = False

    def _check_not_previous_revision(self):
        for doc in self.filtered(lambda record: record.is_plm and record.engineering_state == 'undermodify'):
            raise UserError(_(
                "Tài liệu '%s' là revision cũ đang ở trạng thái Đang sửa đổi. "
                "Vui lòng mở revision mới để chỉnh sửa."
            ) % (doc.name or doc.engineering_code))

    def _check_key_holder_permission(self):
        """Kiểm tra quyền giữ Key độc quyền trước khi Check-in:
        Chỉ áp dụng cho tài liệu PLM (is_plm = True).
        Chỉ kỹ sư giữ Key mới được quyền Check-in để ghi đè dữ liệu tệp lên hệ thống.
        Kể cả Quản trị viên (Admin) cũng phải có Key mới được Check-in.
        Nếu tài liệu chưa có ai giữ Key, phải Check-out trước.
        Tài liệu đã Ban hành (released/obsoleted) bị khóa tuyệt đối, không được Check-in.
        """
        self._check_not_previous_revision()
        for doc in self:
            # BẮT BUỘC: Bỏ qua hoàn toàn đối với các tệp đính kèm không phải tài liệu PLM (như favicon.ico, logo, web assets, chatter,...)
            if not getattr(doc, 'is_plm', False):
                continue

            if doc.engineering_state in ['confirmed', 'released', 'obsoleted']:
                state_desc = "Đã ban hành" if doc.engineering_state == 'released' else ("Đang chờ duyệt" if doc.engineering_state == 'confirmed' else "Lỗi thời")
                raise UserError(_(
                    "Tài liệu '%s' đang ở trạng thái %s (%s). "
                    "Không được phép Check-in hoặc cập nhật bản vẽ!"
                ) % (doc.name or doc.engineering_code, state_desc, doc.engineering_state))

            if doc.is_parent_frozen:
                raise UserError(_(
                    "Tài liệu '%s' thuộc Cụm máy cha '%s' đã ở trạng thái Ban hành / Đóng băng. "
                    "Không được phép Check-in hoặc cập nhật bản vẽ!"
                ) % (doc.name or doc.engineering_code, doc.parent_released_name))

            if not doc.key_holder_id:
                raise UserError(_(
                    "Tài liệu '%s' hiện chưa có ai giữ Key. "
                    "Vui lòng Check-out để nhận Key trước khi Check-in!"
                ) % (doc.name or doc.engineering_code))

            if doc.key_holder_id != self.env.user:
                key_holder_name = doc.key_holder_id.name
                raise UserError(_(
                    "Tài liệu '%s' hiện do kỹ sư '%s' giữ Key. "
                    "Chỉ người giữ Key mới có quyền Check-in để ghi đè dữ liệu. "
                    "Vui lòng liên hệ kỹ sư '%s' hoặc Quản trị viên để chuyển giao Key."
                ) % (doc.name or doc.engineering_code, key_holder_name, key_holder_name))

    # =========================================================================
    # 2. LỊCH SỬ PHIÊN BẢN TỆP (FILE HISTORY - TASK T4)
    # =========================================================================
    history_ids = fields.One2many(
        "plm.document.history",
        "document_id",
        string="Version History",
        readonly=True,
        help="List of previous file snapshots for this document."
    )
    history_count = fields.Integer(
        string="Version Count",
        compute="_compute_history_count",
        store=False,
        help="Total number of historical file versions stored."
    )

    @api.depends("history_ids")
    def _compute_history_count(self):
        for doc in self:
            doc.history_count = len(doc.history_ids)

    def action_view_file_history(self):
        """Mở danh sách lịch sử phiên bản của tài liệu hiện tại."""
        self.ensure_one()
        return {
            "name": _("Lịch sử phiên bản: %s") % (self.name or ""),
            "type": "ir.actions.act_window",
            "res_model": "plm.document.history",
            "view_mode": "list,form",
            "domain": [("document_id", "=", self.id)],
            "context": {"default_document_id": self.id},
        }

    def _create_document_history_snapshot(self, description=None, user_id=None, custom_datas=None):
        """Tạo snapshot phiên bản tệp lưu vào plm.document.history (chống trùng lặp tuyệt đối)."""
        if 'plm.document.history' not in self.env:
            return
        History = self.env['plm.document.history'].sudo()
        for doc in self:
            if not doc.try_lock_for_update(allow_referencing=True):
                raise UserError(_("Tài liệu đang được cập nhật. Vui lòng thử lại."))
            last_history = History.search(
                [('document_id', '=', doc.id), ('event_type', '=', 'snapshot')],
                order='version_number desc, id desc',
                limit=1
            )

            raw_bytes = b""
            snapshot_datas = custom_datas

            if not snapshot_datas:
                if doc.raw:
                    raw_bytes = bytes(doc.raw)
                elif hasattr(History, '_read_attachment_bytes'):
                    raw_bytes = History._read_attachment_bytes(doc)

                if not raw_bytes:
                    db_d = getattr(doc, 'db_datas', None)
                    if db_d:
                        try:
                            raw_bytes = bytes(db_d)
                        except Exception:
                            raw_bytes = db_d if isinstance(db_d, bytes) else b""

                if raw_bytes:
                    import base64
                    try:
                        snapshot_datas = base64.b64encode(raw_bytes).decode()
                    except Exception:
                        snapshot_datas = False
            else:
                if isinstance(snapshot_datas, bytes):
                    raw_bytes = snapshot_datas
                    import base64
                    snapshot_datas = base64.b64encode(raw_bytes).decode()
                elif isinstance(snapshot_datas, str):
                    import base64
                    try:
                        raw_bytes = base64.b64decode(snapshot_datas)
                    except Exception:
                        raw_bytes = snapshot_datas.encode()

            if last_history and not self.env.context.get('force_create_snapshot'):
                previous_bytes = last_history.get_raw_data()
                if previous_bytes == raw_bytes and (raw_bytes or not doc.file_size):
                    continue
            size_bytes = len(raw_bytes) if raw_bytes else (doc.file_size or 0)
            next_ver_num = (last_history.version_number + 1) if last_history else 1
            version_str = f"v{next_ver_num}"
            creator_user = user_id or self.env.user

            # Xác định tên file chuẩn xác từ doc.name hoặc doc.engineering_code (tuyệt đối không dùng doc.cad_name vì là tên phần mềm CAD 'SOLIDWORKS')
            cad_filename = doc.name or doc.engineering_code or 'document'
            if '/' in cad_filename:
                base_part, ext_part = cad_filename.rsplit('/', 1)
                cad_filename = f"{base_part}.{ext_part.lower()}"
            elif '.' not in cad_filename:
                ext = ""
                if hasattr(doc, 'getFileExtension'):
                    ext = doc.getFileExtension(doc)
                if ext:
                    cad_filename = f"{cad_filename}{ext.lower()}"

            History.create({
                'document_id': doc.id,
                'version': version_str,
                'version_number': next_ver_num,
                'datas': snapshot_datas or False,
                'file_name': cad_filename,
                'file_size': size_bytes,
                'user_id': creator_user.id,
                'description': description or _("Lưu khi Check-in bản vẽ"),
            })
            _logger.info(
                f"[TDB PLM] Đã tạo snapshot phiên bản {version_str} cho tài liệu ID {doc.id} ({doc.name}), size: {size_bytes} B"
            )
            # Phát thông báo bus real-time để các máy trạm khác cập nhật tức thời không cần F5
            doc._notify_plm_document_update()

    def _notify_plm_document_update(self):
        """Phát thông báo bus real-time đến tất cả người dùng khi tài liệu có phiên bản mới hoặc cập nhật trạng thái."""
        for doc in self:
            try:
                bus = self.env['bus.bus'].sudo()
                payload = {
                    'document_id': doc.id,
                    'name': doc.name,
                    'engineering_code': doc.engineering_code,
                    'version_count': getattr(doc, 'history_count', 0),
                    'action': 'version_updated',
                }
                # Broadcast channel
                try:
                    bus._sendone('broadcast', 'plm_document_updated', payload)
                except Exception:
                    pass
                try:
                    bus._sendone('plm_document_channel', 'plm_document_updated', payload)
                except Exception:
                    pass
                # Gửi đến tất cả người dùng nội bộ để nhận qua WebSocket/Longpolling
                partners = self.env['res.users'].sudo().search([('share', '=', False)]).mapped('partner_id')
                for partner in partners:
                    try:
                        bus._sendone(partner, 'plm_document_updated', payload)
                    except Exception:
                        pass
            except Exception as e:
                _logger.warning(f"[TDB PLM] Không thể gửi thông báo bus real-time: {e}")

    # =========================================================================
    # 3. QUẢN LÝ FILE THAM CHIẾU ASSEMBLY (RELATED REFERENCES & WHERE-USED)
    # =========================================================================
    child_relation_ids = fields.One2many(
        "ir.attachment.relation",
        "parent_id",
        domain=[("link_kind", "!=", "LyTree")],
        string="Child Documents",
        help="List of child component files referenced by this Assembly."
    )
    drawing_relation_ids = fields.One2many(
        "ir.attachment.relation",
        "parent_id",
        domain=[("link_kind", "=", "LyTree")],
        string="2D Drawing Relations",
        help="Danh sách quan hệ bản vẽ 2D (Layout Tree) liên kết với mô hình 3D này."
    )
    parent_relation_ids = fields.One2many(
        "ir.attachment.relation",
        "child_id",
        domain=[("link_kind", "!=", "LyTree")],
        string="Where Used",
        help="List of parent assemblies referencing this document."
    )
    child_document_count = fields.Integer(
        string="Child Documents Count",
        compute="_compute_relation_counts",
        store=False,
        help="Number of child component references."
    )
    parent_document_count = fields.Integer(
        string="Where Used Count",
        compute="_compute_relation_counts",
        store=False,
        help="Number of parent assemblies using this document."
    )
    is_parent_frozen = fields.Boolean(
        string="Is Parent Frozen",
        compute="_compute_parent_assembly_status",
        store=False,
        help="Đánh dấu True nếu tài liệu này thuộc một Cụm máy cha (Where Used) đã ở trạng thái Đóng băng/Ban hành."
    )
    parent_released_name = fields.Char(
        string="Frozen Parent Name",
        compute="_compute_parent_assembly_status",
        store=False
    )
    linked_product_count = fields.Integer(
        string="Linked Products Count",
        compute="_compute_linked_product_info",
        store=False,
        help="Số lượng sản phẩm linh kiện kỹ thuật liên kết với tài liệu CAD này."
    )
    bom_count = fields.Integer(
        string="BOM Count",
        compute="_compute_bom_info",
        store=False,
        help="Số lượng Định mức vật tư (mrp.bom) liên kết với tài liệu CAD này."
    )

    @api.depends("linkedcomponents")
    def _compute_linked_product_info(self):
        for doc in self:
            doc.linked_product_count = len(doc.linkedcomponents)

    def _get_related_boms(self):
        """Lấy danh sách các bản ghi mrp.bom liên quan đến tài liệu này."""
        self.ensure_one()
        if not self.id:
            return self.env["mrp.bom"]
        return self.env["mrp.bom"].sudo().search([
            ("engineering_revision", "=", self.engineering_revision),
            "|", ("source_id", "=", self.id),
            "&", ("source_id", "=", False), ("product_id", "in", self.linkedcomponents.ids),
        ])

    @api.depends("linkedcomponents")
    def _compute_bom_info(self):
        for doc in self:
            if not doc.id:
                doc.bom_count = 0
                continue
            doc.bom_count = len(doc._get_related_boms())

    def get_all_parent_assemblies(self):
        """Lấy danh sách tất cả các Cụm máy cha (tất cả các cấp Where-Used) chứa tài liệu này."""
        all_parents = self.env['ir.attachment']
        current_docs = self
        visited_ids = set(self.ids)
        while current_docs:
            relations = self.env['ir.attachment.relation'].search([
                ('child_id', 'in', current_docs.ids)
            ])
            parents = relations.mapped('parent_id').filtered(lambda p: p.id not in visited_ids and p.exists())
            if not parents:
                break
            all_parents |= parents
            visited_ids.update(parents.ids)
            current_docs = parents
        return all_parents

    @api.depends("parent_relation_ids", "parent_relation_ids.parent_id.engineering_state")
    def _compute_parent_assembly_status(self):
        for doc in self:
            all_parents = doc.get_all_parent_assemblies()
            frozen_parents = all_parents.filtered(lambda p: p.engineering_state in ['confirmed', 'released', 'obsoleted'])
            if frozen_parents:
                doc.is_parent_frozen = True
                names = [p.name or p.engineering_code or str(p.id) for p in frozen_parents[:3]]
                doc.parent_released_name = ", ".join(names)
            else:
                doc.is_parent_frozen = False
                doc.parent_released_name = False

    @api.depends("child_relation_ids", "parent_relation_ids")
    def _compute_relation_counts(self):
        for doc in self:
            doc.child_document_count = len(doc.child_relation_ids)
            doc.parent_document_count = len(doc.parent_relation_ids)

    def get_child_documents(self, link_kinds=None):
        """Trả về Recordset các tài liệu ir.attachment con trực tiếp của tài liệu hiện tại.
        :param link_kinds: Danh sách loại liên kết (ví dụ: ['HiTree', 'LyTree', 'RfTree']),
                           hoặc chuỗi đơn. Nếu None, lấy tất cả loại liên kết trực tiếp.
        :return: Recordset ir.attachment các tài liệu con trực tiếp.
        """
        self.ensure_one()
        relations = self.child_relation_ids
        if link_kinds is not None:
            if isinstance(link_kinds, str):
                link_kinds = [link_kinds]
            relations = relations.filtered(lambda r: r.link_kind in link_kinds)
        return relations.mapped("child_id").exists()

    def get_where_used_documents(self):
        """Trả về Recordset các tài liệu ir.attachment cha đang trực tiếp sử dụng tài liệu này (Where Used).
        :return: Recordset ir.attachment các tài liệu cha.
        """
        self.ensure_one()
        return self.parent_relation_ids.mapped("parent_id").exists()

    def add_child_reference(self, child_doc_id, configuration="", link_kind="HiTree"):
        """Thêm liên kết tham chiếu cha-con an toàn giữa tài liệu hiện tại và tài liệu con.
        :param child_doc_id: ID (int) hoặc Recordset ir.attachment của tài liệu con.
        :param configuration: Tên cấu hình CAD (mặc định '').
        :param link_kind: Loại liên kết CAD (HiTree, LyTree, RfTree,... mặc định 'HiTree').
        :return: Recordset ir.attachment.relation được tạo hoặc đã tồn tại.
        """
        self.ensure_one()
        if not child_doc_id:
            raise UserError(_("Vui lòng chỉ định tài liệu con cần liên kết."))

        child = self.browse(child_doc_id) if isinstance(child_doc_id, int) else child_doc_id
        if not child.exists():
            raise UserError(_("Tài liệu con không tồn tại trên hệ thống."))

        if self.id == child.id:
            raise UserError(_("Tài liệu không thể tự tham chiếu chính mình làm file con."))

        rel_model = self.env["ir.attachment.relation"]
        link_kind = link_kind or "HiTree"
        configuration = configuration or ""

        # Kiểm tra quan hệ trùng lặp theo đúng unique constraint của Omnia: (parent_id, child_id, link_kind)
        existing = rel_model.search([
            ("parent_id", "=", self.id),
            ("child_id", "=", child.id),
            ("link_kind", "=", link_kind),
        ], limit=1)

        if existing:
            if configuration and existing.configuration != configuration:
                existing.write({"configuration": configuration})
            return existing

        return rel_model.create({
            "parent_id": self.id,
            "child_id": child.id,
            "configuration": configuration,
            "link_kind": link_kind,
        })

    def action_view_child_documents(self):
        """Mở danh sách các tài liệu con liên quan."""
        self.ensure_one()
        child_docs = self.get_child_documents()
        list_view = self.env.ref('plm.ir_attachment_list', raise_if_not_found=False)
        form_view = self.env.ref('plm.view_attachment_form_plm_hinerit', raise_if_not_found=False)
        views = []
        if list_view:
            views.append((list_view.id, 'list'))
        if form_view:
            views.append((form_view.id, 'form'))
        return {
            "name": _("Chi tiết con liên quan: %s") % (self.name or self.engineering_code or self.id),
            "type": "ir.actions.act_window",
            "res_model": "ir.attachment",
            "view_mode": "list,form",
            "views": views or False,
            "domain": [("id", "in", child_docs.ids)],
            "context": {
                "odooPLM": True,
                "default_is_plm": True,
                "form_view_ref": "plm.view_attachment_form_plm_hinerit",
                "list_view_ref": "plm.ir_attachment_list",
            },
        }

    def action_view_where_used_documents(self):
        """Mở danh sách các nơi sử dụng tài liệu này (Where Used)."""
        self.ensure_one()
        parent_docs = self.get_where_used_documents()
        list_view = self.env.ref('plm.ir_attachment_list', raise_if_not_found=False)
        form_view = self.env.ref('plm.view_attachment_form_plm_hinerit', raise_if_not_found=False)
        views = []
        if list_view:
            views.append((list_view.id, 'list'))
        if form_view:
            views.append((form_view.id, 'form'))
        return {
            "name": _("Nơi sử dụng (Where Used): %s") % (self.name or self.engineering_code or self.id),
            "type": "ir.actions.act_window",
            "res_model": "ir.attachment",
            "view_mode": "list,form",
            "views": views or False,
            "domain": [("id", "in", parent_docs.ids)],
            "context": {
                "odooPLM": True,
                "default_is_plm": True,
                "form_view_ref": "plm.view_attachment_form_plm_hinerit",
                "list_view_ref": "plm.ir_attachment_list",
            },
        }

    # =========================================================================
    # TASK HT-1: LIÊN KẾT BẢN VẼ 2D VỚI MÔ HÌNH 3D (2D - 3D LYTREE RELATION)
    # =========================================================================
    has_printout = fields.Boolean(
        string="Has PDF Printout",
        compute="_compute_has_printout",
        store=False,
        help="Checks if the document has a technical PDF printout file."
    )
    preview_pdf_html = fields.Html(
        string="PDF Preview",
        compute="_compute_preview_pdf_html",
        sanitize=False,
        help="Frame for previewing technical PDF in modal."
    )
    printout_name = fields.Char(
        string="Printout Name",
        compute="_getPrintoutName",
        inverse="_inverse_printout_name",
    )
    drawing_count = fields.Integer(
        string="2D Drawing Count",
        compute="_compute_drawing_info",
        store=False,
        help="Number of 2D Drawings (Layout Tree) linked to this 3D model."
    )
    has_drawing = fields.Boolean(
        string="Has 2D Drawings",
        compute="_compute_drawing_info",
        store=False,
        help="Checks if this 3D model has at least one linked 2D drawing."
    )
    source_3d_count = fields.Integer(
        string="Source 3D Models Count",
        compute="_compute_source_3d_info",
        store=False,
        help="Number of source 3D models this 2D drawing represents."
    )
    linked_drawing_ids = fields.Many2many(
        "ir.attachment",
        compute="_compute_drawing_info",
        string="Linked 2D Drawings",
        help="List of 2D Drawings (Layout Tree) linked to this 3D model."
    )
    linked_source_3d_ids = fields.Many2many(
        "ir.attachment",
        compute="_compute_source_3d_info",
        string="Source 3D Models",
        help="List of source 3D models this 2D drawing is linked to."
    )

    @api.depends("printout", "raw", "datas", "name")
    def _compute_has_printout(self):
        for doc in self:
            has_p = bool(doc.printout)
            if not has_p and (doc.name or "").lower().endswith(".pdf"):
                has_p = bool(doc.raw or doc.datas)
            doc.has_printout = has_p

    @api.depends("printout", "raw", "datas", "name", "has_printout")
    def _compute_preview_pdf_html(self):
        for doc in self:
            if not doc.id:
                doc.preview_pdf_html = False
                continue
            if doc.has_printout:
                ts = int(fields.Datetime.now().timestamp())
                pdf_url = f"/plm/ir_attachment_printout/{doc.id}?v={ts}"
                doc.preview_pdf_html = (
                    f'<iframe src="{pdf_url}" '
                    f'style="width: 100%; height: 84vh; border: none; display: block; background: #525659;"></iframe>'
                )
            else:
                doc.preview_pdf_html = (
                    '<div class="d-flex flex-column align-items-center justify-content-center h-100 text-center p-5 text-muted" style="min-height: 60vh;">'
                    '<i class="fa fa-file-pdf-o fa-5x mb-3 text-secondary"></i>'
                    '<h4>Tài liệu chưa có bản in PDF kỹ thuật.</h4>'
                    '<p class="mb-0">Vui lòng tải lên tệp PDF hoặc xuất printout từ phần mềm CAD.</p>'
                    '</div>'
                )

    def _inverse_printout_name(self):
        for doc in self:
            pass

    @api.depends("child_relation_ids", "parent_relation_ids", "child_relation_ids.link_kind", "parent_relation_ids.link_kind")
    def _compute_drawing_info(self):
        """Tính toán số lượng và danh sách bản vẽ 2D liên kết với mô hình 3D."""
        for doc in self:
            if doc.id:
                drawings = doc.get_related_drawings()
                doc.linked_drawing_ids = drawings
                doc.drawing_count = len(drawings)
                doc.has_drawing = bool(doc.drawing_count > 0)
            else:
                doc.linked_drawing_ids = self.env["ir.attachment"]
                doc.drawing_count = 0
                doc.has_drawing = False

    @api.depends("child_relation_ids", "parent_relation_ids", "child_relation_ids.link_kind", "parent_relation_ids.link_kind")
    def _compute_source_3d_info(self):
        """Tính toán số lượng và danh sách mô hình 3D nguồn khi đang ở bản vẽ 2D."""
        for doc in self:
            if doc.id:
                models_3d = doc.get_related_3d_models()
                doc.linked_source_3d_ids = models_3d
                doc.source_3d_count = len(models_3d)
            else:
                doc.linked_source_3d_ids = self.env["ir.attachment"]
                doc.source_3d_count = 0

    def get_related_drawings(self):
        """Trả về Recordset các tài liệu ir.attachment là Bản vẽ 2D (document_type == '2d')
        liên kết với chi tiết 3D hiện tại qua link_kind='LyTree'.
        Tương thích 100% với getRelatedLyTree của Omnia PLM và SolidWorks Add-in.
        """
        self.ensure_one()
        if not self.id:
            return self.env["ir.attachment"]

        drawing_ids = set()
        # 1. Tận dụng hàm chuẩn của Omnia PLM nếu có thể
        try:
            omnia_drawings = self.getRelatedLyTree(self.id, optional_return_type=["2d"])
            if omnia_drawings:
                drawing_ids.update(omnia_drawings)
        except Exception as e:
            _logger.debug(f"[TDB PLM] getRelatedLyTree error: {e}")

        # 2. Truy vấn trực tiếp từ bảng quan hệ ir.attachment.relation để đảm bảo nhận diện 2 chiều
        rel_domain = [
            ("link_kind", "in", ["LyTree", "PkgTree"]),
            "|",
            ("parent_id", "=", self.id),
            ("child_id", "=", self.id),
        ]
        relations = self.env["ir.attachment.relation"].search(rel_domain)
        for rel in relations:
            other = rel.child_id if rel.parent_id.id == self.id else rel.parent_id
            if not other or not other.exists() or other.id == self.id:
                continue
            is_2d = (
                other.document_type == "2d"
                or (other.name and other.name.lower().endswith((".slddrw", ".dwg", ".dxf", ".pdf")))
            )
            if is_2d:
                drawing_ids.add(other.id)

        return self.browse(list(drawing_ids)).exists()

    def get_related_3d_models(self):
        """Trả về Recordset các tài liệu ir.attachment là Mô hình 3D (document_type == '3d')
        liên kết với bản vẽ 2D hiện tại qua link_kind='LyTree'.
        """
        self.ensure_one()
        if not self.id:
            return self.env["ir.attachment"]

        model_ids = set()
        # 1. Tận dụng hàm chuẩn của Omnia PLM nếu có thể
        try:
            omnia_models = self.getRelatedLyTree(self.id, optional_return_type=["3d"])
            if omnia_models:
                model_ids.update(omnia_models)
        except Exception as e:
            _logger.debug(f"[TDB PLM] getRelatedLyTree error: {e}")

        # 2. Truy vấn trực tiếp từ bảng quan hệ ir.attachment.relation
        rel_domain = [
            ("link_kind", "in", ["LyTree", "PkgTree"]),
            "|",
            ("parent_id", "=", self.id),
            ("child_id", "=", self.id),
        ]
        relations = self.env["ir.attachment.relation"].search(rel_domain)
        for rel in relations:
            other = rel.child_id if rel.parent_id.id == self.id else rel.parent_id
            if not other or not other.exists() or other.id == self.id:
                continue
            is_3d = (
                other.document_type == "3d"
                or (other.name and other.name.lower().endswith((".sldprt", ".sldasm", ".prt", ".asm", ".step", ".stp")))
            )
            if is_3d:
                model_ids.add(other.id)

        return self.browse(list(model_ids)).exists()

    def link_drawing_document(self, drawing_doc_id):
        """Liên kết bản vẽ 2D với mô hình 3D hiện tại qua link_kind='LyTree'.
        Sử dụng hàm add_child_reference có sẵn để đảm bảo toàn vẹn dữ liệu.
        :param drawing_doc_id: ID (int) hoặc Recordset ir.attachment của bản vẽ 2D.
        :return: Recordset ir.attachment.relation vừa tạo hoặc đã tồn tại.
        """
        self.ensure_one()
        if not drawing_doc_id:
            raise UserError(_("Vui lòng chỉ định bản vẽ 2D cần liên kết."))

        drawing = self.browse(drawing_doc_id) if isinstance(drawing_doc_id, int) else drawing_doc_id
        if not drawing.exists():
            raise UserError(_("Bản vẽ 2D không tồn tại trên hệ thống."))

        # Kiểm tra an toàn: File được liên kết phải có document_type == '2d' hoặc phần mở rộng là file bản vẽ
        valid_extensions = ('.slddrw', '.dwg', '.dxf', '.pdf')
        has_2d_ext = bool(drawing.name and drawing.name.lower().endswith(valid_extensions))
        is_2d_type = (drawing.document_type == '2d')

        if not (is_2d_type or has_2d_ext):
            raise UserError(_(
                "Tài liệu '%s' không phải là bản vẽ 2D hợp lệ! "
                "(Yêu cầu document_type == '2d' hoặc đuôi file thuộc: .slddrw, .dwg, .dxf, .pdf)"
            ) % (drawing.name or drawing.id))

        # Tự động cập nhật document_type nếu chưa đặt đúng
        if drawing.document_type != '2d':
            drawing.sudo().write({'document_type': '2d'})

        if not self.document_type or self.document_type == 'other':
            if self.name and self.name.lower().endswith(('.sldprt', '.sldasm', '.prt', '.asm', '.step', '.stp')):
                self.sudo().write({'document_type': '3d'})

        # Gọi hàm add_child_reference chuẩn hóa với link_kind='LyTree'
        return self.add_child_reference(drawing.id, link_kind='LyTree')

    def action_view_drawings(self):
        """Action Window mở danh sách / chi tiết các bản vẽ 2D của Part/Assembly hiện tại."""
        self.ensure_one()
        drawings = self.get_related_drawings()
        list_view = self.env.ref("plm.ir_attachment_list", raise_if_not_found=False)
        form_view = self.env.ref("plm.view_attachment_form_plm_hinerit", raise_if_not_found=False)

        if len(drawings) == 1:
            return {
                "name": drawings.name or drawings.engineering_code or _("Bản vẽ 2D"),
                "type": "ir.actions.act_window",
                "res_model": "ir.attachment",
                "res_id": drawings.id,
                "view_mode": "form",
                "views": [(form_view.id, "form")] if form_view else False,
                "context": {
                    "odooPLM": True,
                    "default_is_plm": True,
                    "default_document_type": "2d",
                    "form_view_ref": "plm.view_attachment_form_plm_hinerit",
                },
            }

        views = []
        if list_view:
            views.append((list_view.id, "list"))
        if form_view:
            views.append((form_view.id, "form"))

        return {
            "name": _("Bản vẽ 2D liên kết: %s") % (self.name or self.engineering_code or self.id),
            "type": "ir.actions.act_window",
            "res_model": "ir.attachment",
            "view_mode": "list,form",
            "views": views or False,
            "domain": [("id", "in", drawings.ids)],
            "context": {
                "odooPLM": True,
                "default_is_plm": True,
                "default_document_type": "2d",
                "form_view_ref": "plm.view_attachment_form_plm_hinerit",
                "list_view_ref": "plm.ir_attachment_list",
            },
        }

    def action_open_source_3d(self):
        """Action Window mở chi tiết mô hình 3D gốc khi người dùng đang đứng ở form bản vẽ 2D."""
        self.ensure_one()
        models_3d = self.get_related_3d_models()
        form_view = self.env.ref("plm.view_attachment_form_plm_hinerit", raise_if_not_found=False)
        list_view = self.env.ref("plm.ir_attachment_list", raise_if_not_found=False)

        if len(models_3d) == 1:
            return {
                "name": models_3d.name or models_3d.engineering_code or _("Mô hình 3D"),
                "type": "ir.actions.act_window",
                "res_model": "ir.attachment",
                "res_id": models_3d.id,
                "view_mode": "form",
                "views": [(form_view.id, "form")] if form_view else False,
                "context": {
                    "odooPLM": True,
                    "default_is_plm": True,
                    "default_document_type": "3d",
                    "form_view_ref": "plm.view_attachment_form_plm_hinerit",
                },
            }

        views = []
        if list_view:
            views.append((list_view.id, "list"))
        if form_view:
            views.append((form_view.id, "form"))

        return {
            "name": _("Mô hình 3D nguồn: %s") % (self.name or self.engineering_code or self.id),
            "type": "ir.actions.act_window",
            "res_model": "ir.attachment",
            "view_mode": "list,form",
            "views": views or False,
            "domain": [("id", "in", models_3d.ids)],
            "context": {
                "odooPLM": True,
                "default_is_plm": True,
                "default_document_type": "3d",
                "form_view_ref": "plm.view_attachment_form_plm_hinerit",
                "list_view_ref": "plm.ir_attachment_list",
            },
        }

    def action_open_document_form(self):
        """Mở Form view PLM chi tiết của chính tài liệu này trên Odoo."""
        self.ensure_one()
        form_view = self.env.ref("plm.view_attachment_form_plm_hinerit", raise_if_not_found=False)
        return {
            "name": self.name or self.engineering_code or _("Tài liệu kỹ thuật"),
            "type": "ir.actions.act_window",
            "res_model": "ir.attachment",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(form_view.id, "form")] if form_view else False,
            "target": "current",
            "context": {
                "odooPLM": True,
                "default_is_plm": True,
                "form_view_ref": "plm.view_attachment_form_plm_hinerit",
            },
        }

    def action_open_link_drawing_wizard(self):
        """Mở wizard liên kết bản vẽ 2D với mô hình 3D hiện tại."""
        self.ensure_one()
        return {
            "name": _("Liên kết Bản vẽ 2D với %s") % (self.name or self.engineering_code or self.id),
            "type": "ir.actions.act_window",
            "res_model": "plm.link.drawing.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_parent_id": self.id,
            },
        }

    def action_upload_printout_wizard(self):
        """Mở wizard tải lên bản in PDF kỹ thuật cho tài liệu này."""
        self.ensure_one()
        code = self.engineering_code or self.name or "document"
        rev = self.engineering_revision or 0
        return {
            "name": _("Tải lên bản in PDF: %s") % (self.name or self.engineering_code or self.id),
            "type": "ir.actions.act_window",
            "res_model": "plm.upload.printout.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "active_id": self.id,
                "active_ids": [self.id],
                "active_model": "ir.attachment",
                "default_attachment_id": self.id,
                "default_pdf_filename": f"{code}_{rev}.pdf",
            },
        }

    def action_preview_pdf(self):
        """Mở popup modal xem trước bản in PDF kỹ thuật trực tiếp trên Odoo."""
        self.ensure_one()
        view_id = self.env.ref("tdb_plm_custom.view_plm_attachment_preview_modal", raise_if_not_found=False)
        name_display = self.printout_name or self.engineering_code or self.name or str(self.id)
        return {
            "name": _("Xem trước Bản in PDF: %s") % name_display,
            "type": "ir.actions.act_window",
            "res_model": "ir.attachment",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(view_id.id if view_id else False, "form")],
            "target": "new",
            "context": {"dialog_size": "extra-large"},
        }

    def action_download_printout(self):
        """Tải tệp bản in PDF kỹ thuật trực tiếp về máy trạm."""
        self.ensure_one()
        base_url = self.env["ir.config_parameter"].sudo().get_str("web.base.url")
        return {
            "type": "ir.actions.act_url",
            "url": f"{base_url}/plm/ir_attachment_printout/{self.id}?download=1",
            "target": "self",
        }

    # =========================================================================
    # 4. KIỂM SOÁT TOKEN 180 NGÀY CHO CAD CLIENT
    # =========================================================================
    def _check_cad_access_token(self):
        """Kiểm tra token thiết bị CAD tại tầng ORM:
        Chặn tuyệt đối mọi thao tác lưu bản vẽ, check-in, check-out từ SolidWorks nếu token bị thu hồi hoặc hết hạn.
        Bỏ qua hoàn toàn đối với các thao tác từ Web Browser.
        """
        if self.env.context.get('is_web_operation'):
            return

        try:
            from odoo.http import request
            if request and hasattr(request, 'httprequest'):
                path = getattr(request.httprequest, 'path', '') or ''
                if path.startswith('/web') or path.startswith('/odoo'):
                    return
        except Exception:
            pass

        if 'plm.desktop.token' in self.env.registry:
            token_model = self.env['plm.desktop.token'].sudo()
            tokens = token_model.search([('user_id', '=', self.env.uid)], order='id desc')
            if tokens:
                if any(t.is_revoked for t in tokens):
                    raise UserError(_("Thiết bị CAD đã bị Quản trị viên thu hồi quyền truy cập. Vui lòng liên hệ Quản trị viên."))
                now = fields.Datetime.now()
                active = [t for t in tokens if (not t.is_revoked) and t.expires_at and (t.expires_at > now)]
                if not active:
                    raise UserError(_("Phiên làm việc CAD 180 ngày đã hết hạn. Vui lòng bấm 'Execute New Login' từ SolidWorks để tiếp tục."))

    # =========================================================================
    # 4. THAO TÁC CHECK-OUT VÀ CHECK-IN
    # =========================================================================
    def _clean_invalid_checkouts(self):
        """Tự động dọn dẹp các bản ghi check-out không hợp lệ của tài liệu đã Ban hành / Chờ duyệt / Lỗi thời."""
        try:
            invalid_co = self.env['plm.checkout'].sudo().search([
                ('documentid.engineering_state', 'in', ['confirmed', 'released', 'obsoleted', 'undermodify'])
            ])
            if invalid_co:
                _logger.info(f"[TDB PLM] Tự động giải phóng {len(invalid_co)} bản ghi checkout của tài liệu đã ban hành/chờ duyệt/lỗi thời.")
                invalid_co.with_context(skip_checkin_audit=True).unlink()
        except Exception as e:
            _logger.warning(f"[TDB PLM] Lỗi dọn dẹp invalid checkout: {e}")

    def canCheckOut(self, showError=False):
        """Mở rộng canCheckOut: Chỉ cho phép Check-out tài liệu khi ở trạng thái Dự thảo (draft).
        Tài liệu đã Ban hành (released), Chờ duyệt (confirmed) hoặc Lỗi thời (obsoleted) bị khóa tuyệt đối.
        Đồng thời chặn Check-out nếu tài liệu thuộc Cụm máy cha (Where Used) đã ở trạng thái Ban hành / Đóng băng.
        """
        for doc in self:
            if doc.engineering_state not in ['draft', False]:
                state_desc = "Đã ban hành" if doc.engineering_state == 'released' else ("Đang chờ duyệt" if doc.engineering_state == 'confirmed' else "Lỗi thời")
                msg = _("Tài liệu '%s' đang ở trạng thái %s (%s) nên không thể Check-out.") % (
                    doc.name or doc.engineering_code, state_desc, doc.engineering_state
                )
                if showError:
                    raise UserError(msg)
                return False, msg

            if doc.is_parent_frozen:
                msg = _("Tài liệu '%s' thuộc Cụm máy cha '%s' đã ở trạng thái Ban hành / Đóng băng nên không thể Check-out.") % (
                    doc.name or doc.engineering_code, doc.parent_released_name
                )
                if showError:
                    raise UserError(msg)
                return False, msg
        return super().canCheckOut(showError=showError)

    def canCheckOut1(self, host_name='', host_pws=''):
        """Kiểm tra quyền Check-out cho SolidWorks CAD Client:
        Tài liệu đã Ban hành (released), Chờ duyệt (confirmed), Lỗi thời (obsoleted) hoặc thuộc Cụm máy cha đã Ban hành:
        Phải trả về 'check_out_released' theo đúng chuẩn OdooPLM gốc.
        """
        for docBrws in self:
            if docBrws.engineering_state == 'undermodify':
                return docBrws.id, 'check_out_released', _(
                    "Tài liệu '%(name)s' đang mở ở revision %(revision)s cũ. "
                    "Hãy mở đúng revision Bản thảo trong Advanced Search rồi Check-out lại.",
                    name=docBrws.name or docBrws.engineering_code,
                    revision=docBrws.engineering_revision,
                )
            if docBrws.engineering_state not in ['draft', False]:
                msg = _("Unable to check-Out document %s that is in state %s") % (
                    docBrws.name or docBrws.engineering_code, docBrws.engineering_state
                )
                return docBrws.id, 'check_out_released', msg

            if docBrws.is_parent_frozen:
                msg = _("Unable to check-Out document %s because parent assembly %s is released") % (
                    docBrws.name or docBrws.engineering_code, docBrws.parent_released_name
                )
                return docBrws.id, 'check_out_released', msg

            if docBrws.is_plm and docBrws.key_holder_id and docBrws.key_holder_id != self.env.user:
                return docBrws.id, 'check_out_by_user', docBrws._checkout_conflict(docBrws.key_holder_id)
            check_out, check_out_browser = docBrws.isCheckedOutByMeOr(host_name, host_pws)
            if check_out:
                msg = _("Unable to check-Out document %s that is already checked Out By %s") % (
                    docBrws.name or docBrws.engineering_code, docBrws.checkout_user
                )
                return docBrws.id, 'check_out_by_me', msg
            else:
                if check_out_browser:
                    msg = _("Unable to check-Out document %s that is already checked out by user %s on %s, %s") % (
                        docBrws.name or docBrws.engineering_code, docBrws.checkout_user, host_name, host_pws
                    )
                    return docBrws.id, 'check_out_by_user', msg
                else:
                    return docBrws.id, 'check_in', ''
        return False, 'not_found', 'No document found'

    @api.model
    def clientCanCheckOut(self, doc_attrs):
        """Resolve the same CAD document for preflight and recursive check-out."""
        if not doc_attrs:
            return False, 'not_found', _("Không nhận được thông tin tài liệu CAD.")
        attributes = doc_attrs if isinstance(doc_attrs, list) else [doc_attrs]
        workstation = attributes[0]
        hostname, pws_path = workstation.get("HOST_NAME", ""), workstation.get("HOST_PWS", "")
        for values in attributes:
            doc = self._legacy_cad_checkout_document(values, hostname=hostname, pws_path=pws_path)
            if doc:
                target = doc._cad_checkout_document_for_workspace(hostname, pws_path)
                result = target.canCheckOut1(hostname, pws_path)
                if result[1] != 'check_in' or target != doc:
                    _logger.info("CAD checkout preflight: requested_id=%r requested_revision=%r resolved_id=%s "
                                 "resolved_revision=%s state=%s result=%s",
                                 values.get("id") or values.get("_id") or values.get("documentID"),
                                 values.get("engineering_revision"), target.id, target.engineering_revision,
                                 target.engineering_state, result[1])
                return result
        _logger.info("CAD checkout preflight unresolved: requested_id=%r requested_revision=%r",
                     workstation.get("id") or workstation.get("_id") or workstation.get("documentID"),
                     workstation.get("engineering_revision"))
        return False, 'not_found', _("Không xác định được revision của tài liệu CAD. "
                                     "Hãy chọn đúng revision trong Advanced Search rồi mở lại.")

    def _plm_checkouts(self):
        return self.env["plm.checkout"].sudo().search([("documentid", "in", self.ids)])

    @api.depends("key_holder_id", "checkout_ids.userid")
    def _get_checkout_state(self):
        super()._get_checkout_state()
        for doc in self.filtered("key_holder_id"):
            doc.checkout_user = doc.key_holder_id.display_name

    def _lock_checkout_documents(self):
        if self and len(self.try_lock_for_update(allow_referencing=True)) != len(self):
            raise UserError(_("Tài liệu đang được cập nhật. Vui lòng thử lại."))
        self.invalidate_recordset()

    def _checkout_conflict(self, holder):
        self.ensure_one()
        return _("Tài liệu '%(document)s' đang được kỹ sư '%(holder)s' giữ Key hoặc Check-out.",
                 document=self.name or self.engineering_code, holder=holder.display_name)

    @api.model
    def _cad_document_opened_in_workspace(self, code, hostname, pws_path):
        if not code or not hostname or not pws_path:
            return self.browse()
        opened = self.env["plm.cad.open"].sudo().search([
            ("userid", "=", self.env.uid),
            ("operation_type", "=", "open"),
            ("engineering_code", "=", code),
            ("hostname", "=", hostname),
            ("pws_path", "=", pws_path),
        ], order="create_date desc, id desc", limit=1)
        return self.search([("id", "=", opened.document_id.id), ("is_plm", "=", True)]) if opened else self.browse()

    def _cad_checkout_document_for_workspace(self, hostname, pws_path, require_same_content=True):
        """Resolve a stale Assembly ID from the last exact open in this CAD workspace."""
        self.ensure_one()
        if not self.is_solidworks_assembly or self.engineering_state != "undermodify":
            return self
        draft = self._cad_document_opened_in_workspace(self.engineering_code, hostname, pws_path)
        if (draft and draft.engineering_state == "draft" and draft.engineering_revision > self.engineering_revision
                and draft.company_id == self.company_id and draft.name == self.name
                and (not require_same_content or (
                    self.checksum and draft.checksum == self.checksum and draft.file_size == self.file_size
                ))):
            return draft
        return self

    def _check_checkout_candidate(self, user_id):
        self.check_access("write")
        self._check_not_previous_revision()
        if self.engineering_state not in ("draft", False) or self.is_parent_frozen:
            raise UserError(_("Không thể Check-out tài liệu '%s' ở trạng thái hiện tại.") % self.display_name)
        if self.key_holder_id and self.key_holder_id.id != user_id:
            raise UserError(self._checkout_conflict(self.key_holder_id))

    def _checkout_documents(self, documents, hostname, pws_path):
        self.ensure_one()
        documents |= self
        documents._lock_checkout_documents()
        existing = documents._plm_checkouts()
        references = (documents - self)._readonly_checkout_references()
        documents -= references
        independent = existing.filtered(lambda row: (
            row.documentid == self and not row.checkout_root_id and documents == self
        ))
        own = existing.filtered(lambda row: row.userid == self.env.user
                                 and (row.checkout_root_id == self or row in independent))
        conflicts = existing - own
        if conflicts:
            raise UserError(conflicts[0].documentid._checkout_conflict(conflicts[0].userid))
        for doc in documents:
            doc._check_checkout_candidate(self.env.uid)
        if own:
            if own.documentid != documents:
                raise UserError(_("Lượt Check-out của '%s' đã có phạm vi khác. Hãy kết thúc lượt hiện tại trước.") % self.name)
            documents.filtered(lambda doc: not doc.key_holder_id).sudo().write({"key_holder_id": self.env.uid})
            return own
        checkout_model = self.env["plm.checkout"]
        checkout_model.check_access("create")
        return checkout_model.sudo().create([
            {"documentid": doc.id, "userid": self.env.uid, "hostname": hostname,
             "hostpws": pws_path, "checkout_root_id": self.id if len(documents) > 1 else False}
            for doc in documents
        ])

    def _readonly_checkout_references(self):
        return self.filtered(lambda doc: doc.engineering_state in ("released", "obsoleted", "undermodify")
                             or doc.is_parent_frozen)

    key_transfer_root_id = fields.Many2one("ir.attachment", index=True, copy=False, ondelete="restrict")

    def _key_scope(self):
        self.ensure_one()
        checkout = self._plm_checkouts()._checkout_scope()
        root = self.key_transfer_root_id or checkout.checkout_root_id.with_env(self.env)
        reserved = self.sudo().search([("key_transfer_root_id", "=", root.id)]) if root else self.browse()
        return self | checkout.documentid.with_env(self.env) | reserved.with_env(self.env)

    def _cad_checkout_tree(self):
        self.ensure_one()
        if self.key_transfer_root_id:
            if self.key_transfer_root_id != self:
                raise UserError(_("Hãy Check-out cụm Assembly '%s' để nhận cả lượt được bàn giao.") %
                                self.key_transfer_root_id.display_name)
            return self._key_scope()
        documents = self
        pending = self
        relations = self.env["ir.attachment.relation"].sudo()
        while pending:
            children = relations.search([
                ("parent_id", "in", pending.ids), ("link_kind", "in", ("HiTree", "RfTree")),
            ]).child_id.with_env(self.env)
            pending = children - documents
            documents |= pending
        return documents

    def download_structure(self, hostname, hostpws, latest=False):
        self.ensure_one()
        if not self.is_solidworks_assembly:
            return super().download_structure(hostname, hostpws, latest=latest)
        assembly = self.get_latest_version() if latest else self
        return super(IrAttachment, assembly).download_structure(hostname, hostpws, latest=False)

    def _active_checkout_scope(self):
        rows = self._plm_checkouts()
        if any(len(rows.filtered(lambda row: row.documentid == doc)) != 1 for doc in self):
            raise UserError(_("Bạn chưa Check-out tài liệu này. Vui lòng Check-out trước khi Check-in."))
        return rows._checkout_scope()

    def _require_own_checkout(self):
        self._check_key_holder_permission()
        rows = self._plm_checkouts()
        for doc in self:
            matches = rows.filtered(lambda row: row.documentid == doc and row.userid == self.env.user)
            if len(matches) != 1:
                raise UserError(_("Bạn chưa Check-out tài liệu này. Vui lòng Check-out trước khi Check-in."))

    def checkout(self, hostName, hostPws, showError=True, user_id=False):
        """Khóa tài liệu Check-out:
        Chặn đứng Check-out nếu tài liệu đã Ban hành (released), Chờ duyệt (confirmed), Lỗi thời (obsoleted)
        hoặc thuộc Cụm máy cha đã Ban hành.
        """
        self._check_cad_access_token()
        if not self.filtered("is_plm"):
            return super().checkout(hostName, hostPws, showError=showError, user_id=user_id)
        self.ensure_one()
        try:
            with self.env.cr.savepoint():
                if user_id and user_id != self.env.uid:
                    raise UserError(_("Không thể Check-out thay người khác."))
                target = self._cad_checkout_document_for_workspace(hostName, hostPws)
                existing = target._plm_checkouts()
                retry = existing.filtered(lambda row: row.checkout_root_id == target and row.userid == self.env.user)
                documents = retry._checkout_scope().documentid.with_env(self.env) if retry else target._cad_checkout_tree()
                rows = target._checkout_documents(documents, hostName, hostPws)
                return rows.filtered(lambda row: row.documentid == target).id, ""
        except (UserError, AccessError) as exc:
            if showError:
                raise
            return False, str(exc)

    def action_web_checkout(self):
        """Cho phép kỹ sư bấm Check-out trực tiếp trên Web Browser để lấy file."""
        self.ensure_one()
        self._check_not_previous_revision()
        if self.is_parent_frozen:
            raise UserError(_(
                "Tài liệu '%s' thuộc Cụm máy cha '%s' đã ở trạng thái Ban hành / Đóng băng. "
                "Không được phép Check-out trên Web!"
            ) % (self.name or self.engineering_code, self.parent_released_name))
        self.with_context(is_web_operation=True).checkout(f"Web ({self.env.user.name})", "web_browser", showError=True)
        return {
            'type': 'ir.actions.client',
            'tag': 'reload',
        }

    def _check_in(self):
        if not self.filtered("is_plm"):
            return super()._check_in()
        self.ensure_one()
        self._finish_plm_checkout(self)
        return True

    def _finish_plm_checkout(self, selected, cad=False):
        """Validate and finish complete check-out scopes inside one transaction."""
        selected.check_access("write")
        selected._check_key_holder_permission()
        scope = selected._active_checkout_scope()
        documents = scope.documentid.with_env(self.env)
        if scope.checkout_root_id - self:
            raise UserError(_("Check in the Assembly root to finish its check-out."))
        documents._lock_checkout_documents()
        if scope != selected._active_checkout_scope():
            raise UserError(_("The check-out changed. Please retry."))
        documents.check_access("write")
        documents._require_own_checkout()
        documents._checkSavingError()
        for doc in documents:
            if doc.engineering_state not in ("draft", False) or doc.has_error or not doc.name or not doc.file_size:
                raise UserError(_("Cannot check in '%s'. Verify the document state and the last CAD save.") % doc.name)
        documents._create_document_history_snapshot(
            description=_("Lưu khi Check-in bản vẽ"), user_id=self.env.user,
        )
        scoped_rows = scope.filtered("checkout_root_id") if cad else scope.browse()
        if scoped_rows:
            self.env["plm.cad.open"].sudo().with_context(
                tdb_assembly_check_in=ASSEMBLY_CHECK_IN_CONTEXT,
            ).create([
                {
                    "document_id": row.documentid.id,
                    "userid": self.env.uid,
                    "hostname": row.hostname,
                    "pws_path": row.hostpws,
                    "operation_type": ASSEMBLY_CHECK_IN,
                }
                for row in scoped_rows
            ])
        scope.unlink()
        return documents

    def is_last_save_ok(self):
        threads = self.env["plm.dbthread"]
        cad_opens = self.env["plm.cad.open"].sudo()
        for document in self:
            thread = threads.get_last_dbthread(
                f"{document.engineering_code}_{document.engineering_revision}"
            )
            if thread.done and thread.error_message:
                saved = cad_opens.getLastCadSave(document)
                if not saved or saved.create_date <= thread.write_date:
                    return False
        return True

    def action_web_checkin(self):
        self.ensure_one()
        self.with_context(is_web_operation=True)._check_in()
        return {"type": "ir.actions.client", "tag": "reload"}

    is_solidworks_assembly = fields.Boolean(compute="_compute_is_solidworks_assembly")

    @api.depends("name", "is_plm")
    def _compute_is_solidworks_assembly(self):
        for doc in self:
            doc.is_solidworks_assembly = doc.is_plm and (doc.name or "").lower().endswith(".sldasm")

    def action_web_undo_checkout(self):
        self.ensure_one()
        self.check_access("write")
        self._check_key_holder_permission()
        scope = self._active_checkout_scope()
        documents = scope.documentid.with_env(self.env)
        documents._lock_checkout_documents()
        documents._require_own_checkout()
        scope.with_context(skip_checkin_audit=True).unlink()
        self.message_post(body=_("Hủy Check-out"), message_type="notification")
        documents._notify_plm_document_update()
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_clear_error(self):
        """Xóa trạng thái lỗi lưu tệp (has_error / S.ERR) để mở khóa tài liệu."""
        self.ensure_one()
        try:
            key = f"{self.engineering_code}_{self.engineering_revision}"
            threads = self.env['plm.dbthread'].sudo().search([('name', '=', key)])
            if threads:
                threads.write({'error_message': False})
        except Exception as e:
            _logger.info(f"[TDB PLM] Clear dbthread error: {e}")
        self.invalidate_recordset(['has_error'])
        return {
            'type': 'ir.actions.client',
            'tag': 'reload',
        }

    # =========================================================================
    # 5. KHÓA LẤY KEY (LOCK), FORCE UNLOCK & BÀN GIAO KEY
    # =========================================================================
    def action_lock_key(self):
        """Keep old RPC callers on the exclusive check-out workflow."""
        return self.action_web_checkout()

    def action_transfer_key(self):
        return self.with_context(tdb_key_action="to_user").action_open_transfer_key_wizard()

    def action_unlock_key(self):
        return self.with_context(tdb_key_action="release").action_open_transfer_key_wizard()

    def action_force_unlock(self):
        """Phá khóa cưỡng chế / Chuyển giao Key dành cho Quản trị viên PLM hoặc Trưởng phòng."""
        return self.with_context(tdb_force_unlock=True).action_open_transfer_key_wizard()

    def action_open_transfer_key_wizard(self):
        """Mở popup chuyển giao quyền giữ Key (Force Unlock cho Admin khi không giữ Key, Unlock cho người giữ Key)."""
        self.ensure_one()
        self._check_not_previous_revision()
        if self.engineering_state not in ('draft', False):
            raise UserError(_("Tài liệu '%s' đã ở trạng thái Ban hành (%s). Không thể chuyển giao hoặc mở khóa Key.") % (
                self.name or self.engineering_code, self.engineering_state
            ))
        if self.is_parent_frozen:
            raise UserError(_("Tài liệu '%s' thuộc Cụm máy cha '%s' đã ở trạng thái Ban hành / Đóng băng. Không thể chuyển giao hoặc mở khóa Key.") % (
                self.name or self.engineering_code, self.parent_released_name
            ))
        is_admin = self.env.user.has_group('plm.group_plm_admin') or self.env.user.has_group('base.group_system') or self.env.is_admin()
        is_holder = (self.key_holder_id == self.env.user)
        force_unlock = self.env.context.get('tdb_force_unlock', False)

        if force_unlock and (not is_admin or is_holder or not self.key_holder_id):
            raise UserError(_("Quản trị viên chỉ được Buộc mở khóa khi người khác đang giữ Key."))
        if not is_holder and not force_unlock:
            raise UserError(_("Bạn không có quyền chuyển giao hoặc mở khóa Key. Chỉ Quản trị viên PLM hoặc người đang giữ Key mới được phép thực hiện."))

        title = _("Unlock") if is_holder and not force_unlock else _("Force Unlock")
        return {
            'name': title,
            'type': 'ir.actions.act_window',
            'res_model': 'plm.transfer.key.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_document_id': self.id,
                'default_current_key_holder_id': self.key_holder_id.id if self.key_holder_id else False,
                'tdb_force_unlock': force_unlock,
                'default_transfer_type_holder': self.env.context.get('tdb_key_action', 'to_user'),
                'default_transfer_type_admin': 'release',
            }
        }

    # =========================================================================
    # 6. CÁC HÀM CAD CHẶN LƯU, CHECK-IN & BẢO VỆ CLIENT COM
    # =========================================================================
    @api.model
    def _resolve_cad_doc(self, arg):
        """Hàm phụ trợ tìm bản ghi ir.attachment từ tham số dict/id/name từ CAD Client."""
        if not arg:
            return self.browse()
        if isinstance(arg, int):
            return self.browse(arg)
        if isinstance(arg, models.Model):
            return arg
        if isinstance(arg, dict):
            doc_id = arg.get("id") or arg.get("_id") or arg.get("documentID")
            if doc_id:
                doc = self.browse(doc_id)
                if doc.exists():
                    return doc
            eng_code = arg.get("engineering_code")
            doc_rev = arg.get("engineering_revision")
            doc_name = arg.get("name") or arg.get("datas_fname")
            if eng_code:
                domain = [("engineering_code", "=", eng_code)]
                if doc_rev is not None and doc_rev is not False:
                    domain.append(("engineering_revision", "=", doc_rev))
                doc = self.search(domain, limit=1)
                if doc:
                    return doc
                doc = self.search([("engineering_code", "=", eng_code)], limit=1)
                if doc:
                    return doc
            if doc_name:
                doc = self.search([("name", "=", doc_name)], limit=1)
                if doc:
                    return doc
                if "." in doc_name:
                    base_name = doc_name.rsplit(".", 1)[0]
                    doc = self.search([("engineering_code", "=", base_name)], limit=1)
                    if doc:
                        return doc
        return self.browse()

    @api.model
    def _cad_checkin_preflight_document(self, values):
        """Resolve legacy Assembly metadata using the caller's active CAD checkout."""
        document = self._resolve_cad_doc(values)
        if (not document or not document.exists() or not document.is_solidworks_assembly
                or document.engineering_state != "undermodify"):
            return document
        document.check_access("read")
        domain = [
            ("userid", "=", self.env.uid),
            ("documentid.engineering_code", "=", document.engineering_code),
            ("documentid.engineering_state", "=", "draft"),
            ("documentid.key_holder_id", "=", self.env.uid),
            ("hostname", "!=", False), ("hostpws", "!=", False),
        ]
        for field, key in (("hostname", "HOST_NAME"), ("hostpws", "HOST_PWS")):
            if values.get(key):
                domain.append((field, "=", values[key]))
        rows = self.env["plm.checkout"].sudo().search(domain, limit=2)
        if len(rows) != 1:
            return document
        target = document._cad_checkout_document_for_workspace(rows.hostname, rows.hostpws, require_same_content=False)
        if target.id != rows.documentid.id:
            return document
        cad_checkout = self.env["plm.cad.open"].sudo().search_count([
            ("document_id", "=", target.id),
            ("userid", "=", self.env.uid),
            ("operation_type", "=", "check-out"),
            ("hostname", "=", rows.hostname),
            ("pws_path", "=", rows.hostpws),
            ("create_date", ">=", rows.create_date),
        ], limit=1)
        return target if cad_checkout else document

    @api.model
    def preCheckInRecursive_all(self, doc_props):
        self._check_cad_access_token()
        if not doc_props:
            return super().preCheckInRecursive_all(doc_props)
        values = json.loads(doc_props[0]) if isinstance(doc_props[0], str) else doc_props[0]
        root = self._cad_checkin_preflight_document(values)
        if not root:
            return super().preCheckInRecursive_all(doc_props)
        root._check_key_holder_permission()
        normalized = dict(values, _id=root.id)
        self._set_checkout_payload_revision(normalized, root)
        _logger.info("CAD check-in preflight: root_id=%s revision=%s", root.id, root.engineering_revision)
        return super().preCheckInRecursive_all([json.dumps(normalized), *doc_props[1:]])

    @api.model
    def preCheckInRecursive(self, doc_props, **kwargs):
        """Chặn Check-in đơn lẻ/đệ quy cũ nếu tài liệu đã Ban hành hoặc không giữ Key."""
        self._check_cad_access_token()
        if doc_props:
            dict_props = json.loads(doc_props) if isinstance(doc_props, str) else doc_props
            root_id = self._resolve_cad_doc(dict_props)
            if root_id:
                if root_id.engineering_state in ['confirmed', 'released', 'obsoleted']:
                    state_desc = "Đã ban hành" if root_id.engineering_state == 'released' else ("Đang chờ duyệt" if root_id.engineering_state == 'confirmed' else "Lỗi thời")
                    raise UserError(_(
                        "Tài liệu '%s' đang ở trạng thái %s (%s). "
                        "Không được phép Check-in hoặc cập nhật bản vẽ!"
                    ) % (root_id.name or root_id.engineering_code, state_desc, root_id.engineering_state))
                root_id._check_key_holder_permission()
        return super().preCheckInRecursive(doc_props, **kwargs)

    @api.model
    def SaveOrUpdate(self, documents, default=None):
        """Lưu / Cập nhật tài liệu CAD:
        Bảo vệ tài liệu đã Ban hành (released), Chờ duyệt (confirmed), Lỗi thời (obsoleted):
        Tuyệt đối không ghi đè, đặt hasSaved = False, hasUpdated = False để SolidWorks không lưu lại.
        """
        self._check_cad_access_token()
        self._clean_invalid_checkouts()
        writable_docs = []
        readonly_docs = []
        for doc_vals in (documents or []):
            doc = self._resolve_cad_doc(doc_vals)
            if doc and doc.engineering_state in ['confirmed', 'released', 'obsoleted', 'undermodify']:
                doc_copy = dict(doc_vals)
                doc_copy['documentID'] = doc.id
                doc_copy['hasSaved'] = False
                doc_copy['hasUpdated'] = False
                readonly_docs.append(doc_copy)
            else:
                writable_docs.append(doc_vals)

        res = []
        if writable_docs:
            res = super().SaveOrUpdate(writable_docs, default=default)
        res.extend(readonly_docs)
        return res

    @api.model
    def CheckSaveUpdate(self, documents, default=None):
        """Kiểm tra lưu tài liệu CAD:
        Đối với tài liệu đã Ban hành (released), Chờ duyệt (confirmed), Lỗi thời (obsoleted):
        Tuyệt đối đặt hasSaved = False (không được phép lưu/ghi đè), không đánh dấu xanh trong Multi Edit Parts!
        """
        self._check_cad_access_token()
        self._clean_invalid_checkouts()
        res = super().CheckSaveUpdate(documents, default=default)
        for doc_dict in res:
            doc = self._resolve_cad_doc(doc_dict)
            if doc and doc.engineering_state in ['confirmed', 'released', 'obsoleted', 'undermodify']:
                doc_dict['hasSaved'] = False
        return res

    @api.model
    def CheckIn(self, attrs):
        """Chặn Check-in đơn lẻ khi tài liệu đã Ban hành hoặc không giữ Key hoặc token hết hạn."""
        self._check_cad_access_token()
        doc = self._resolve_cad_doc(attrs)
        if doc:
            if doc.engineering_state in ['confirmed', 'released', 'obsoleted']:
                state_desc = "Đã ban hành" if doc.engineering_state == 'released' else ("Đang chờ duyệt" if doc.engineering_state == 'confirmed' else "Lỗi thời")
                raise UserError(_(
                    "Tài liệu '%s' đang ở trạng thái %s (%s). "
                    "Không được phép Check-in hoặc cập nhật bản vẽ!"
                ) % (doc.name or doc.engineering_code, state_desc, doc.engineering_state))

            if doc.is_parent_frozen:
                raise UserError(_(
                    "Tài liệu '%s' thuộc Cụm máy cha '%s' đã ở trạng thái Ban hành / Đóng băng. "
                    "Không được phép Check-in hoặc cập nhật bản vẽ!"
                ) % (doc.name or doc.engineering_code, doc.parent_released_name))
            doc._check_key_holder_permission()
        return super().CheckIn(attrs)

    @api.model
    def CheckInRecursive(self, request, default=None):
        self._check_cad_access_token()
        doc = self._exact_cad_checkout_document(request[0])
        if not doc:
            return []
        return doc._finish_plm_checkout(doc).read(["name"])

    @api.model
    def _exact_cad_checkout_document(self, values):
        domain = [("is_plm", "=", True)]
        doc_id = values.get("id") or values.get("ent_id") or values.get("_id") or values.get("documentID")
        if doc_id:
            domain.append(("id", "=", doc_id))
        elif values.get("engineering_code"):
            domain.append(("engineering_code", "=", values["engineering_code"]))
            revision = values.get("engineering_revision")
            if revision is not None and revision is not False and revision != "":
                domain.append(("engineering_revision", "=", revision))
        else:
            return self.browse()
        docs = self.search(domain, limit=2)
        return docs if len(docs) == 1 else self.browse()

    @api.model
    def _legacy_cad_checkout_document(self, values, scope=None, hostname="", pws_path=""):
        """Use the document code and revision used by the legacy checkout RPC."""
        code = values.get("engineering_code")
        revision = values.get("engineering_revision")
        domain = [("is_plm", "=", True)]
        if scope is not None:
            domain.append(("id", "in", scope.ids))
        download_id = values.get("ent_id")
        if download_id:
            selected = self.search(domain + [("id", "=", download_id)], limit=1)
            if selected and (not code or selected.engineering_code == code):
                return selected
            return self.browse()
        if code and revision is not None and revision is not False and revision != "":
            domain.extend([("engineering_code", "=", code), ("engineering_revision", "=", revision)])
            matches = self.search(domain, limit=2)
            if len(matches) <= 1:
                return matches
            doc = self._exact_cad_checkout_document(values)
            return doc if doc and doc in self.search(domain + [("id", "=", doc.id)], limit=1) else self.browse()
        explicit_id = values.get("id") or values.get("ent_id") or values.get("_id") or values.get("documentID")
        if explicit_id:
            doc = self._exact_cad_checkout_document(values)
            return doc if doc and (scope is None or doc in scope) else self.browse()
        if not code:
            return self.browse()
        if scope is not None:
            matches = self.search(domain + [("engineering_code", "=", code)], limit=2)
            return matches if len(matches) == 1 else self.browse()
        return (self._cad_document_opened_in_workspace(code, hostname, pws_path)
                or self._exact_cad_checkout_document(values))

    @api.model
    def preCheckOutRecursive(self, comp_vals=""):
        """Bảo vệ preCheckOutRecursive khỏi lỗi JSON rỗng hoặc không hợp lệ từ SolidWorks."""
        self._check_cad_access_token()
        if not comp_vals or (isinstance(comp_vals, str) and not comp_vals.strip()):
            return json.dumps([])
        try:
            payload = json.loads(comp_vals) if isinstance(comp_vals, str) else comp_vals
            resolved_ids = set()
            for _component, values, _relation in payload:
                hostname, pws_path = values.get("HOST_NAME", ""), values.get("HOST_PWS", "")
                doc = self._legacy_cad_checkout_document(values, hostname=hostname, pws_path=pws_path)
                if doc:
                    target = doc._cad_checkout_document_for_workspace(hostname, pws_path)
                    self._set_checkout_payload_revision(values, target)
                    if target.engineering_state == "draft" and (
                        target != doc or target == self._cad_document_opened_in_workspace(
                            target.engineering_code, hostname, pws_path
                        )
                    ):
                        resolved_ids.add(target.id)
            result = json.loads(super().preCheckOutRecursive(json.dumps(payload)))
            for item in result:
                doc = self._exact_cad_checkout_document(item)
                if doc and doc.key_holder_id and doc.key_holder_id != self.env.user:
                    item.update(checkout=False, err_msg=doc._checkout_conflict(doc.key_holder_id))
                elif doc and doc.id in resolved_ids and item.get("newer"):
                    item.update(checkout=True, newer=False, err_msg="")
            return json.dumps(result)
        except Exception as e:
            _logger.warning(f"[TDB PLM] preCheckOutRecursive warning: {e}")
            return json.dumps([])

    @staticmethod
    def _set_checkout_payload_revision(values, document):
        values.update(id=document.id, name=document.name, engineering_code=document.engineering_code,
                      engineering_revision=document.engineering_revision)
        for key in ("ent_id", "_id", "documentID"):
            if key in values:
                values[key] = document.id

    @api.model
    def CheckOutRecursive(self, structure="", pws_path="", hostname="", force=False):
        self._check_cad_access_token()
        try:
            payload = json.loads(structure) if isinstance(structure, str) and structure.strip() else structure
        except ValueError:
            return json.dumps([])
        if isinstance(payload, dict):
            payload = [payload]
        if not payload and pws_path:
            filename = os.path.basename(pws_path.replace(chr(92), "/"))
            matches = self.search([("is_plm", "=", True), ("name", "=", filename)], limit=2)
            if len(matches) == 1:
                payload = [{"id": matches.id, "name": matches.name, "engineering_code": matches.engineering_code,
                            "engineering_revision": matches.engineering_revision}]
        if not isinstance(payload, list) or not payload or not all(isinstance(item, dict) for item in payload):
            return json.dumps([])

        try:
            with self.env.cr.savepoint():
                root_item = next((item for item in payload if item.get("is_root")), payload[0])
                hostname = hostname or root_item.get("HOST_NAME", "")
                pws_path = pws_path or root_item.get("HOST_PWS", "")
                requested_root = self._legacy_cad_checkout_document(root_item, hostname=hostname, pws_path=pws_path)
                if not requested_root:
                    self._raise_cad_checkout_resolution_error(root_item)
                root = requested_root._cad_checkout_document_for_workspace(hostname, pws_path)
                rows = root._plm_checkouts()
                retry = rows.filtered(lambda row: row.checkout_root_id == root and row.userid == self.env.user)
                tree = root._cad_checkout_tree()
                documents = retry._checkout_scope().documentid.with_env(self.env) if retry else tree
                allowed = documents | (tree - root)._readonly_checkout_references()
                pairs = []
                for item in payload:
                    if item is root_item:
                        doc = root
                    else:
                        doc = self._legacy_cad_checkout_document(item, scope=allowed)
                    if not doc:
                        self._raise_cad_checkout_resolution_error(item, root)
                    pairs.append((item, doc))
                editable = root._checkout_documents(documents, hostname, pws_path).documentid.with_env(self.env)
                for doc in editable:
                    doc.setupCadOpen(hostname, pws_path, operation_type="check-out")
        except (UserError, AccessError) as exc:
            for item in payload:
                item.update(checkout=False, err_msg=str(exc))
        else:
            for item, doc in pairs:
                item.update(checkout=doc in editable, err_msg="")
                self._set_checkout_payload_revision(item, doc)
            _logger.info("CAD recursive checkout: requested_root_id=%s resolved_root_id=%s checked_out_ids=%s",
                         requested_root.id, root.id, editable.ids)
        return json.dumps(payload)

    @api.model
    def _raise_cad_checkout_resolution_error(self, item, root=None):
        code = str(item.get("engineering_code") or "")[:128]
        revision = str(item.get("engineering_revision", ""))[:24]
        _logger.info("CAD recursive checkout unresolved: root_id=%s document_id=%r code=%r revision=%r",
                     root.id if root else None, str(item.get("id") or item.get("_id") or item.get("documentID"))[:24],
                     code, revision)
        raise UserError(_("Không xác định được tài liệu CAD '%(code)s', revision '%(revision)s' cho lượt Check-out này.",
                          code=code or _("không rõ mã kỹ thuật"), revision=revision or _("không rõ")))

    def saveStructure(self, arguments):
        """Chặn lưu cấu trúc lắp ráp CAD khi token hết hạn."""
        self._check_cad_access_token()
        return super().saveStructure(arguments)

    def _tdb_sync_state_record(self, record, vals):
        """Ghi trạng thái engineering_state an toàn qua _tdb_internal_write (nếu có tdb_custom_plm) hoặc write chuẩn."""
        if not record or not record.exists() or not vals:
            return
        target = record.sudo().with_context(skip_released_freeze=True, skip_key_holder_check=True, odooPLM=False)
        if hasattr(target, '_tdb_internal_write'):
            target._tdb_internal_write(vals)
        else:
            target.write(vals)

    def _tdb_sync_linked_components_state(self, state):
        """Đồng bộ trạng thái engineering_state từ tài liệu CAD sang các Linh kiện liên kết."""
        if not state:
            return
        for doc in self:
            if not getattr(doc, 'is_plm', False) or not getattr(doc, 'linkedcomponents', False):
                continue
            for comp in doc.linkedcomponents:
                if comp.engineering_state != state:
                    try:
                        target_tmpl = comp.product_tmpl_id or comp
                        self._tdb_sync_state_record(target_tmpl, {'engineering_state': state})
                    except Exception as e:
                        _logger.debug(f"[TDB PLM] Sync component state error: {e}")

    def _commonWFAction(self, writable, state, check):
        """Đồng bộ trạng thái linh kiện liên kết và tài liệu con khi tài liệu chuyển trạng thái workflow.
        Khi tài liệu chuyển sang confirmed / released / obsoleted, tự động nhả Key (key_holder_id = False)
        và dọn bản ghi plm.checkout cho cả tài liệu cha lẫn tài liệu con.
        """
        res = super()._commonWFAction(writable, state, check)
        docs_to_release_key = self.env['ir.attachment']
        for doc in self:
            if getattr(doc, 'is_plm', False):
                if state in ['confirmed', 'released', 'obsoleted']:
                    docs_to_release_key |= doc
                # 1. Đồng bộ linh kiện liên kết
                doc._tdb_sync_linked_components_state(state)
                # 2. Đồng bộ các tài liệu con (HiTree) khi cụm cha được xác nhận hoặc ban hành
                if state in ['confirmed', 'released', 'obsoleted']:
                    child_docs = doc.get_child_documents()
                    for child in child_docs:
                        if state == 'confirmed' and child.engineering_state == 'released':
                            continue
                        docs_to_release_key |= child
                        child_vals = {}
                        if child.engineering_state != state:
                            child_vals['engineering_state'] = state
                        if child.key_holder_id:
                            child_vals['key_holder_id'] = False
                        if child_vals:
                            try:
                                self._tdb_sync_state_record(child, child_vals)
                            except Exception as e:
                                _logger.debug(f"[TDB PLM] Sync child doc state on workflow: {e}")
                        child._tdb_sync_linked_components_state(state)

        if docs_to_release_key:
            docs_with_key = docs_to_release_key.filtered(lambda d: d.key_holder_id)
            if docs_with_key:
                try:
                    self._tdb_sync_state_record(docs_with_key, {'key_holder_id': False})
                except Exception as e:
                    _logger.debug(f"[TDB PLM] Clear key_holder_id on workflow: {e}")
            try:
                self.env['plm.checkout'].sudo().search([('documentid', 'in', docs_to_release_key.ids)]).with_context(skip_error_check=True, skip_checkin_audit=True).unlink()
            except Exception as e:
                _logger.debug(f"[TDB PLM] Clear plm.checkout on workflow: {e}")
        return res

    @api.model
    def createFromProps(self, documentAttribute={}, dbThread=False, hostName=False, hostPws=False):
        """Chặn sửa thuộc tính tài liệu từ hộp thoại Properties của SolidWorks nếu đã Ban hành / Chờ duyệt."""
        self._check_cad_access_token()
        eng_code = documentAttribute.get("engineering_code", False)
        eng_rev = documentAttribute.get("engineering_revision", 0)
        try:
            eng_rev_int = int(eng_rev) if eng_rev is not None else 0
        except (ValueError, TypeError):
            eng_rev_int = 0

        target_doc = False
        if eng_code:
            target_doc = self.search([
                ("engineering_code", "=", eng_code),
                ("engineering_revision", "=", eng_rev_int),
                ("is_plm", "=", True)
            ], limit=1)
            if not target_doc:
                target_doc = self.search([
                    ("engineering_code", "=", eng_code),
                    ("is_plm", "=", True)
                ], order="engineering_revision desc, id desc", limit=1)

        if not target_doc:
            doc_name = documentAttribute.get("name") or documentAttribute.get("KEY", "")
            if doc_name:
                target_doc = self.search([
                    ("name", "=", doc_name),
                    ("is_plm", "=", True)
                ], order="engineering_revision desc, id desc", limit=1)

        if target_doc:
            target_doc._check_not_previous_revision()
        if target_doc and target_doc.engineering_state in ['confirmed', 'released', 'obsoleted']:
            state_desc = "Đã ban hành" if target_doc.engineering_state == 'released' else ("Đang chờ duyệt" if target_doc.engineering_state == 'confirmed' else "Lỗi thời")
            raise UserError(_(
                "Tài liệu '%s' đang ở trạng thái %s (%s). "
                "Không được phép chỉnh sửa thuộc tính từ SolidWorks!"
            ) % (target_doc.name or target_doc.engineering_code, state_desc, target_doc.engineering_state))

        return super().createFromProps(documentAttribute=documentAttribute, dbThread=dbThread, hostName=hostName, hostPws=hostPws)

    @api.model
    def saveSingleLevel(self, clientArg):
        """Lưu tài liệu CAD và giữ nguyên các chi tiết tham chiếu đã đóng băng."""
        self._check_cad_access_token()
        component_props, document_props, thread_code = clientArg[0]
        _logger.info(
            "CAD comment trace: document_code=%r revision=%r "
            "document_desc_modify_present=%s document_desc_modify_nonempty=%s "
            "part_desc_modify_present=%s part_desc_modify_nonempty=%s "
            "document_fields=%s part_fields=%s",
            document_props.get('engineering_code'),
            document_props.get('engineering_revision'),
            'desc_modify' in document_props,
            bool(document_props.get('desc_modify')),
            'desc_modify' in component_props,
            bool(component_props.get('desc_modify')),
            sorted(document_props),
            sorted(component_props),
        )
        hostname, pws_path = clientArg[1:3]
        document = self.getDocumentBrws(document_props).filtered('is_plm')
        thread_rows = self.env['plm.dbthread'].search([
            ('threadCode', '=', thread_code), ('create_uid', '=', self.env.uid), ('done', '=', False),
        ]) if thread_code else self.env['plm.dbthread']
        thread_documents = set(thread_rows.mapped('documement_name_version'))
        if document and document.is_solidworks_assembly and document.engineering_state == 'undermodify':
            target = self._cad_checkin_preflight_document(dict(document_props, HOST_NAME=hostname, HOST_PWS=pws_path))
            if target != document and thread_documents.intersection(document._cad_save_thread_keys()):
                component_code = component_props.get('engineering_code')
                components = target.linkedcomponents.filtered(lambda part: (
                    part.engineering_code == component_code
                    and part.engineering_revision == target.engineering_revision
                ))
                if len(components) != 1:
                    raise UserError(_("Không xác định được linh kiện của bản thảo '%s' để lưu Assembly.") % target.name)
                target._lock_checkout_documents()
                target._require_own_checkout()
                normalized_component = dict(component_props, engineering_revision=components.engineering_revision)
                normalized_document = dict(document_props, engineering_code=target.engineering_code,
                                           engineering_revision=target.engineering_revision, name=target.name)
                action, product_id, document_id = super().saveSingleLevel([
                    (normalized_component, normalized_document, thread_code), *clientArg[1:],
                ])
                # The legacy CAD client registered the old revision in this save transaction.
                # Keep its key for completion and consider it for the upload decision.
                if action == 'jump' and document_id == target.id:
                    candidate_rows = self.env['plm.dbthread'].search([
                        ('documement_name_version', 'in', list(
                            document._cad_save_thread_keys() | target._cad_save_thread_keys()
                        )),
                        ('done', '=', False),
                    ])
                    if candidate_rows and int(thread_code) == max(int(row.threadCode) for row in candidate_rows):
                        action = 'upload'
                return action, product_id, document_id
        if document and document.engineering_state in ('confirmed', 'released', 'obsoleted', 'undermodify'):
            _, component = self.env['product.product']._resolve_cad_part_revision(component_props)
            if component and component in document.linkedcomponents and self._is_cad_save_reference(
                document, thread_documents, hostname, pws_path,
            ):
                return 'jump', component.id, document.id
        return super().saveSingleLevel(clientArg)

    def _cad_save_thread_keys(self):
        self.ensure_one()
        return {f'{value}_{self.engineering_revision}' for value in (self.engineering_code, self.name) if value}

    @api.model
    def _is_cad_save_reference(self, document, thread_documents, hostname, pws_path):
        if not hostname or not pws_path or not thread_documents.intersection(document._cad_save_thread_keys()):
            return False
        parents = self.env['plm.checkout'].search([
            ('userid', '=', self.env.uid),
            ('hostname', '=', hostname),
            ('hostpws', '=', pws_path),
            ('documentid.is_plm', '=', True),
            ('documentid.engineering_state', '=', 'draft'),
        ]).documentid
        for parent in parents.filtered('is_solidworks_assembly'):
            if parent == document or parent.key_holder_id != self.env.user:
                continue
            if thread_documents.intersection(parent._cad_save_thread_keys()):
                return True
            previous = self.search([
                ('is_plm', '=', True), ('engineering_code', '=', parent.engineering_code),
                ('company_id', '=', parent.company_id.id), ('engineering_state', '=', 'undermodify'),
                ('engineering_revision', '<', parent.engineering_revision),
            ])
            if any(thread_documents.intersection(old._cad_save_thread_keys())
                   and self._cad_checkin_preflight_document({
                       'id': old.id, 'HOST_NAME': hostname, 'HOST_PWS': pws_path,
                   }) == parent
                   for old in previous):
                return True
        return False

    @api.model
    def sent_check_out_requests(self, document_id, host_name=None, host_pws=None):
        # Legacy SolidWorks sends all three arguments inside one XML-RPC array.
        if isinstance(document_id, (list, tuple)) and host_name is None and host_pws is None:
            if len(document_id) != 3:
                raise UserError(_("Invalid CAD check-in request arguments."))
            document_id, host_name, host_pws = document_id
        document = self.browse([document_id]).exists()
        if not document:
            return True
        document.check_access("read")
        _document_id, action, _message = document.canCheckOut1(host_name, host_pws)
        if action != "check_out_by_user":
            return True

        holder = document.key_holder_id or document._getCheckOutUser()
        if not holder or holder == self.env.user:
            return True

        # Validate the caller before scheduling notifications. Mail inherits its
        # context for post-commit delivery under Odoo's service user.
        self._check_cad_active_token()
        self.env["mail.activity"].with_context(odooPLM=False).create({
            "res_id": document.id,
            "res_model_id": self.env["ir.model"]._get_id(self._name),
            "user_id": holder.id,
            "summary": _("Check-In request"),
            "note": _("User %(user)s requested this document to make modifications.",
                      user=self.env.user.display_name),
            "activity_type_id": self.env.ref("plm.mail_activity_check_out_request").id,
            "date_deadline": fields.Date.context_today(document),
        })
        return True

    @api.model
    def CheckIn2(self, request, default=None, force=False):
        self._check_cad_access_token()
        if not request:
            return []
        try:
            done = self.CheckInRecursive2(request[0], default=default, force=force, recursive=False)
        except (AccessError, UserError) as error:
            _checkin_trace.debug("CheckIn2 uid=%s fault=%s", self.env.uid, type(error).__name__)
            raise
        _checkin_trace.debug("CheckIn2 uid=%s response_items=%s", self.env.uid, int(bool(done)))
        return [request[0]] if done else []

    def _preCheckInRecursive_all(self, root_id):
        if not root_id.is_plm:
            return super()._preCheckInRecursive_all(root_id)
        # An independent checkout only owns the root. The CAD structure can
        # include children checked out separately, including legacy rows without a key.
        rows = root_id._plm_checkouts().filtered(
            lambda row: row.userid == self.env.user and row.checkout_root_id == root_id
        )
        documents = root_id | rows._checkout_scope().documentid.with_env(self.env)
        result = {"to_check_2d": [], "to_check_3d": [], "info": [], "root_ent": False}
        delta = self.getPlmDTDelta()
        for doc in documents:
            doc.check_access("read")
            data, status = self.fill_up_check_in_status(doc, delta, doc == root_id)
            bucket = "info"
            if status == "to_check":
                bucket = "to_check_3d" if doc.is3D() else "to_check_2d"
            result[bucket].append(data)
        return result

    @api.model
    def CheckInRecursive2(self, involved_docs_dict, **kargs):
        self._check_cad_access_token()
        data = json.loads(involved_docs_dict) if isinstance(involved_docs_dict, str) else involved_docs_dict or {}
        if _checkin_trace.isEnabledFor(logging.DEBUG) and kargs.get("recursive") is False:
            allowed_fields = ("id", "ent_id", "_id", "documentID", "engineering_revision", "checked")
            rows = [
                {field: values[field] for field in allowed_fields
                 if type(values.get(field)) in (int, bool)}
                for values in data.get("to_check_in", [])
                if isinstance(values, dict)
            ]
            _checkin_trace.debug(
                "CheckIn2 uid=%s force=%s to_check_in=%s",
                self.env.uid, kargs.get("force") is True, json.dumps(rows),
            )
        listed, selected = self.browse(), self.browse()
        for values in data.get("to_check_in", []):
            doc = self._exact_cad_checkout_document(values)
            if not doc:
                raise UserError(_("The requested CAD document or revision could not be identified."))
            listed |= doc
            if values.get("checked") or kargs.get("force"):
                selected |= doc
        if not selected:
            return True
        # Some CAD clients send a separate check-in for each member after
        # the first call has already finished the complete Assembly checkout.
        idle = selected - selected._plm_checkouts().documentid.with_env(self.env)
        if idle:
            completed = self.env["plm.cad.open"].sudo().search([
                ("document_id", "in", idle.ids),
                ("userid", "=", self.env.uid),
                ("operation_type", "=", ASSEMBLY_CHECK_IN),
                ("create_date", ">=", fields.Datetime.subtract(fields.Datetime.now(), minutes=2)),
            ]).document_id.with_env(self.env)
            selected -= completed
        if selected:
            listed._finish_plm_checkout(selected, cad=True)
        return True

    @api.model_create_multi
    def create(self, vals_list):
        """Set the PLM access node for new documents."""
        if self.env.context.get('odooPLM'):
            self._check_cad_access_token()
        for vals in vals_list:
            if not self.env.su and (vals.get("is_plm") or self.env.context.get("default_is_plm")):
                vals.pop("key_holder_id", None)
                vals.pop("key_transfer_root_id", None)
            if (
                vals.get('is_plm', self.env.context.get('default_is_plm'))
                and not vals.get('res_model', self.env.context.get('default_res_model'))
                and not vals.get('plm_access_id')
            ):
                vals['plm_access_id'] = self._get_plm_access_for(vals.get('engineering_code')).id
        return super().create(vals_list)

    def update_component_preview(self, product_id=False):
        return super(IrAttachment, self.with_context(tdb_cad_component_preview=_CAD_COMPONENT_PREVIEW)
                     ).update_component_preview(product_id=product_id)

    def write(self, vals):
        """Kế thừa write của ir.attachment:
        1. Kiểm tra quyền giữ Key nếu có thay đổi nội dung file (chỉ áp dụng cho tài liệu PLM).
        2. Tự động lưu snapshot phiên bản cũ vào plm.document.history khi nội dung file thay đổi.
        3. Chặn cập nhật từ CAD khi token hết hạn.
        4. Đóng băng tài liệu khi đã Ban hành (released/obsoleted): không cho sửa tên, mã, hoặc tệp.
        """
        # The product image can be backed by a legacy attachment marked as PLM.
        # Its binary belongs to the image field, separate from the CAD document.
        if (self.env.su and self.env.context.get("tdb_cad_component_preview") is _CAD_COMPONENT_PREVIEW
                and set(vals) == {"raw"}):
            previews = self.filtered(lambda attachment: (
                attachment.res_model in ("product.template", "product.product")
                and attachment.res_field in _PRODUCT_IMAGE_FIELDS
            ))
            if previews:
                super(IrAttachment, previews).write(vals)
                self -= previews
                if not self:
                    return True

        # Chặn sửa tên tài liệu, mã kỹ thuật hoặc tệp CAD khi tài liệu đã ban hành (released) hoặc obsoleted
        if {'key_holder_id', 'key_transfer_root_id'}.intersection(vals) and not self.env.su and any(self.mapped('is_plm')):
            raise UserError(_("Use Check-out or Transfer Key to change the key holder."))

        restricted_fields = {'name', 'engineering_code', 'raw', 'datas', 'db_datas', 'store_fname'}
        attempted_restricted = restricted_fields.intersection(vals.keys())
        if attempted_restricted or vals.get('key_holder_id') or vals.get('engineering_writable'):
            self._check_not_previous_revision()
        if attempted_restricted and not (self.env.su and self.env.context.get('skip_released_freeze')):
            for doc in self:
                if getattr(doc, 'is_plm', False) and doc.engineering_state in ['released', 'obsoleted']:
                    # Cho phép nếu là thao tác chuyển đổi trạng thái khỏi ban hành
                    if 'engineering_state' in vals and vals['engineering_state'] not in ['released', 'obsoleted']:
                        continue
                    raise UserError(_(
                        "Tài liệu '%s' đã ở trạng thái Ban hành (%s). "
                        "Không được phép thay đổi tên tài liệu, mã kỹ thuật hoặc tệp bản vẽ!"
                    ) % (doc.name or doc.engineering_code, doc.engineering_state))

        has_file_change = bool({'raw', 'datas', 'db_datas', 'store_fname'} & vals.keys())
        if has_file_change and not (self.env.su and self.env.context.get("skip_key_holder_check")):
            documents = self.filtered("is_plm")
            documents._lock_checkout_documents()
            documents._require_own_checkout()
        protected_metadata = {
            'name', 'description', 'engineering_code', 'engineering_revision', 'engineering_state',
        }

        if ((has_file_change or protected_metadata & vals.keys())
                and not (self.env.su and self.env.context.get('skip_key_holder_check'))):
            for doc in self:
                # BẮT BUỘC: Chỉ kiểm tra quyền giữ Key đối với tài liệu PLM (is_plm = True)
                # Bỏ qua hoàn toàn các file hệ thống (favicon.ico, logo công ty, tệp đính kèm chatter,...)
                if not getattr(doc, 'is_plm', False):
                    continue
                if has_file_change and not doc.key_holder_id:
                    raise UserError(_(
                        "Tài liệu '%s' hiện chưa có ai giữ Key. "
                        "Vui lòng Check-out để nhận Key trước khi cập nhật tệp/Check-in!"
                    ) % (doc.name or doc.engineering_code))
                changed_metadata = any(
                    (doc[field] or False) != (vals[field] or False)
                    for field in protected_metadata & vals.keys()
                )
                if ((has_file_change or changed_metadata) and doc.key_holder_id
                        and doc.key_holder_id != self.env.user):
                    key_holder_name = doc.key_holder_id.name
                    raise UserError(_(
                        "Tài liệu '%s' hiện do kỹ sư '%s' giữ Key. "
                        "Chỉ người giữ Key mới có quyền cập nhật tệp lên hệ thống. "
                        "Vui lòng liên hệ kỹ sư '%s' hoặc Quản trị viên để chuyển giao Key."
                    ) % (doc.name or doc.engineering_code, key_holder_name, key_holder_name))

        if has_file_change and not self.env.context.get('skip_document_history'):
            if 'plm.document.history' in self.env:
                history_desc = vals.pop('history_description', None)
                for doc in self:
                    if getattr(doc, 'is_plm', False):
                        prev_user = (self.env.user if history_desc else
                                     doc.write_uid or doc.create_uid or self.env.user)
                        doc._create_document_history_snapshot(
                            description=history_desc or _("Lưu bản vẽ trước khi cập nhật"),
                            user_id=prev_user
                        )

        if self.env.context.get('odooPLM'):
            self._check_cad_access_token()

        # Tự động nhả Key khi tài liệu chuyển sang trạng thái khóa (confirmed / released / obsoleted)
        if vals.get('engineering_state') in ('confirmed', 'released', 'obsoleted', 'undermodify'):
            vals['key_holder_id'] = False

        res = super().write(vals)

        if vals.get('engineering_state') in ('confirmed', 'released', 'obsoleted', 'undermodify'):
            new_state = vals['engineering_state']
            plm_docs = self.filtered(lambda d: getattr(d, 'is_plm', False))
            if plm_docs:
                try:
                    self.env['plm.checkout'].sudo().search([
                        ('documentid', 'in', plm_docs.ids)
                    ]).with_context(skip_error_check=True, skip_checkin_audit=True).unlink()
                except Exception as e:
                    _logger.debug(f"[TDB PLM] Clear plm.checkout on write state: {e}")
                if new_state != 'undermodify':
                    plm_docs._tdb_sync_linked_components_state(new_state)

        return res

    # =========================================================================
    # 7. CHUẨN HÓA NHẬT KÝ CHATTER CHO CHECK-OUT & CHECK-IN
    # =========================================================================
    def message_post(self, **kwargs):
        """Chuẩn hóa nhật ký Chatter cho các sự kiện Check-out và Check-in:
        Ghi rõ người thực hiện, máy trạm bằng văn bản thuần ERP (không icon, không bullet).
        """
        body = kwargs.get('body', '')
        body_str = str(body or '').strip()

        if 'Checked-Out ID' in body_str:
            user_name = self.env.user.name
            hostname = ''
            if self.checkout_ids:
                co = self.checkout_ids[0]
                if co.userid:
                    user_name = co.userid.name
                if co.hostname:
                    hostname = co.hostname
            if not hostname:
                hostname = self.env.context.get('hostname') or 'CAD Client'

            kwargs['body'] = Markup(_(
                "<p>"
                "Khóa tài liệu (Check-out)<br/>"
                "Người thực hiện: %s<br/>"
                "Máy trạm: %s"
                "</p>"
            )) % (user_name, hostname)

        elif body_str == 'Checked-In' or body_str == _('Checked-In'):
            if self.env.context.get('skip_checkin_audit'):
                return self.env['mail.message']
            user_name = self.env.user.name
            kwargs['body'] = Markup(_(
                "<p>"
                "Mở khóa tài liệu (Check-in)<br/>"
                "Người thực hiện: %s"
                "</p>"
            )) % user_name

        return super().message_post(**kwargs)

    # =========================================================================
    # 8. ĐỒNG BỘ TỪ BẢN VẼ CAD SANG SẢN PHẨM & ĐỊNH MỨC VẬT TƯ BOM (HT-2.1 & HT-2.2)
    # =========================================================================
    def _clean_product_name(self):
        """Lấy tên hiển thị sạch của sản phẩm từ tài liệu CAD (loại bỏ phần mở rộng CAD nếu có)."""
        self.ensure_one()
        name = (self.name or "").strip()
        cad_exts = [
            ".sldprt", ".sldasm", ".slddrw",
            ".prt", ".asm", ".drw",
            ".step", ".stp", ".iges", ".igs",
            ".dwg", ".dxf", ".pdf"
        ]
        lower_name = name.lower()
        for ext in cad_exts:
            if lower_name.endswith(ext):
                name = name[:-len(ext)].strip()
                break
        return name or self.engineering_code or self.name or _("Linh kiện PLM")

    def _cad_document_opened_for_editing(self, document_attrs, component_attrs):
        code = document_attrs.get("engineering_code") or component_attrs.get("engineering_code")
        if not code:
            return self.browse()
        domain = [
            ("userid", "=", self.env.uid),
            ("operation_type", "=", "open"),
            ("engineering_code", "=", code),
            ("hostname", "!=", False),
            ("pws_path", "!=", False),
        ]
        for field, key in (("hostname", "HOST_NAME"), ("pws_path", "HOST_PWS")):
            value = document_attrs.get(key) or component_attrs.get(key)
            if value:
                domain.append((field, "=", value))
        cad_open = self.env["plm.cad.open"].sudo()
        if len(cad_open._read_group(domain, ["hostname", "pws_path"], limit=2)) != 1:
            return self.browse()
        opened = cad_open.search(domain, order="create_date desc, id desc", limit=1)
        document = self.search([("id", "=", opened.document_id.id), ("is_plm", "=", True)])
        if document and document.is_solidworks_assembly and document.engineering_state == "draft":
            return document
        return self.browse()

    def _GetproductDocumentID(self, clientArgs):
        component_attrs, document_attrs = clientArgs
        explicit_id = (document_attrs.get("id") or document_attrs.get("ent_id")
                       or document_attrs.get("_id") or document_attrs.get("documentID"))
        document_revision = document_attrs.get("engineering_revision")
        exact_doc = self._exact_cad_checkout_document(document_attrs)
        if explicit_id and not exact_doc:
            return False, False
        if exact_doc:
            hostname = document_attrs.get("HOST_NAME") or component_attrs.get("HOST_NAME", "")
            pws_path = document_attrs.get("HOST_PWS") or component_attrs.get("HOST_PWS", "")
            exact_doc = exact_doc._cad_checkout_document_for_workspace(hostname, pws_path)
        if not explicit_id and (document_revision is None or document_revision is False or document_revision == ""):
            exact_doc = self._cad_document_opened_for_editing(document_attrs, component_attrs) or exact_doc

        product, document = super()._GetproductDocumentID(clientArgs)
        legacy_document = document
        if exact_doc:
            document = exact_doc
            code = component_attrs.get("engineering_code")
            if code:
                domain = [("id", "in", document.linkedcomponents.ids), ("engineering_code", "=", code)]
                configuration = component_attrs.get("configuration_name")
                if configuration:
                    domain.append(("configuration_name", "=", configuration))
                linked = self.env["product.product"].search(domain, limit=2)
                if len(linked) == 1:
                    product = linked
                elif legacy_document != document and (not product or product not in document.linkedcomponents):
                    product = False
        _logger.info("CAD editing lookup: requested_document_id=%r requested_document_revision=%r "
                     "requested_product_revision=%r resolved_document_id=%s resolved_revision=%s resolved_product_id=%s",
                     explicit_id, document_revision, component_attrs.get("engineering_revision"),
                     document.id if document else False, document.engineering_revision if document else False,
                     product.id if product else False)
        document_code = document_attrs.get("engineering_code")
        if not document and document_code and not document_code.lower().endswith((".sldprt", ".sldasm")):
            matches = self.search([
                ("is_plm", "=", True),
                ("engineering_code", "in", [document_code + ".sldprt", document_code + ".sldasm"]),
                ("engineering_revision", "=", document_attrs.get("engineering_revision", 0)),
            ], limit=2)
            if len(matches) == 1:
                document = matches

        if not document and document_code:
            matches = self.search([
                ("is_plm", "=", True),
                ("name", "=", document_code),
                ("engineering_revision", "=", document_attrs.get("engineering_revision", 0)),
            ], limit=2)
            if len(matches) == 1:
                document = matches

        if product or not document:
            return product, document

        # Legacy SolidWorks can send a Part code without its file extension.
        # Only use a linked Part at the requested revision, with an unambiguous match.
        code = component_attrs.get("engineering_code")
        revision = component_attrs.get("engineering_revision", document.engineering_revision)
        linked = self.env["product.product"].search([
            ("id", "in", document.linkedcomponents.ids),
            ("engineering_revision", "=", revision),
        ])
        if code and code != "-":
            stem = code.casefold()
            document_codes = {value.casefold() for value in (document.engineering_code, document.name) if value}
            if stem not in document_codes:
                linked = linked.filtered(lambda part: any(
                    value.casefold() in (stem, stem + ".sldprt", stem + ".sldasm")
                    for value in (part.engineering_code, part.default_code) if value
                ))
        if len(linked) == 1:
            product = linked
        return product, document

    def _get_or_create_related_product(self, *, keep_draft=False):
        """Resolve a product at the exact revision of this CAD document."""
        self.ensure_one()
        if not self.try_lock_for_update():
            raise UserError(_("This CAD document is being updated. Please try again."))
        revision = self.engineering_revision or 0
        linked_products = self.linkedcomponents.sudo()
        product = linked_products.filtered(lambda part: part.engineering_revision == revision)[:1]
        if product:
            if self.preview and not product.image_1920 and product.engineering_state == "draft":
                try:
                    product.write({"image_1920": self.preview})
                except Exception as e:
                    _logger.debug(f"[TDB PLM] Không thể cập nhật ảnh preview sản phẩm: {e}")
            return product

        Product = self.env["product.product"].sudo()
        clean_name = self._clean_product_name()
        linked_product = linked_products[:1]
        linked_code = linked_product.engineering_code
        revision_domain = [("engineering_revision", "=", revision)]
        code_candidates = [
            c for c in [self.engineering_code, self.name, clean_name] if c
        ]

        # CAD filenames can differ from the linked Engineering Part's code.
        if linked_code and linked_code != "-":
            product = Product.search(revision_domain + [("engineering_code", "=", linked_code)], limit=1)
        else:
            for code in code_candidates:
                product = Product.search(revision_domain + [
                    "|", ("engineering_code", "=", code), ("default_code", "=", code),
                ], limit=1)
                if product:
                    break

        # 3. Nếu chưa có, tạo mới sản phẩm lưu kho chuẩn Odoo 20
        if not product:
            engineering_code = linked_code if linked_code and linked_code != "-" else self.engineering_code
            primary_code = engineering_code or clean_name
            prod_vals = {
                "name": linked_product.name or clean_name or primary_code,
                "default_code": linked_product.default_code or primary_code,
                "type": "consu",
                "is_storable": True,
            }
            if engineering_code:
                prod_vals["engineering_code"] = engineering_code
            prod_vals.update(engineering_revision=revision, engineering_state="draft")
            if self.preview:
                prod_vals["image_1920"] = self.preview

            product = Product.create(prod_vals)
            if not keep_draft and self.engineering_state and self.engineering_state != "draft":
                try:
                    self._tdb_sync_state_record(product.product_tmpl_id or product, {"engineering_state": self.engineering_state})
                except Exception as e:
                    _logger.debug(f"[TDB PLM] Không thể đồng bộ engineering_state cho sản phẩm mới: {e}")

        wrong_revisions = linked_products.filtered(
            lambda part: part.engineering_code == product.engineering_code
            and part.engineering_revision != revision
        )
        self.sudo().write({"linkedcomponents": [
            *((3, part.id) for part in wrong_revisions),
            (4, product.id),
        ]})

        return product

    def _latest_assembly_child_revision(self, child, link_kind):
        self.ensure_one()
        if (self.engineering_state != "draft" or not self.is_solidworks_assembly
                or link_kind not in ("HiTree", "RfTree") or not child.engineering_code
                or child.document_type != "3d" or child.engineering_branch_parent_id):
            return child
        return self.env["ir.attachment"].search([
            ("is_plm", "=", True),
            ("engineering_code", "=", child.engineering_code),
            ("company_id", "=", child.company_id.id),
            ("document_type", "=", child.document_type),
            ("engineering_branch_parent_id", "=", False),
            ("engineering_state", "in", ("draft", "confirmed", "released")),
            ("engineering_revision", ">", child.engineering_revision),
            ("id", "!=", self.id),
        ], order="engineering_revision desc, id desc", limit=1) or child

    def _refresh_child_revisions_for_bom(self):
        """Use the latest revision of each child code in a draft assembly."""
        self.ensure_one()
        if self.engineering_state != "draft":
            return 0
        updated = 0
        for relation in self.child_relation_ids:
            child = relation.child_id
            if relation.link_kind == "LyTree" or not child or not child.engineering_code:
                continue
            latest = self._latest_assembly_child_revision(child, relation.link_kind)
            if latest == child:
                continue
            if self.child_relation_ids.filtered(
                lambda other: other.id != relation.id and other.child_id == latest
                and other.link_kind == relation.link_kind
            ):
                continue
            relation.sudo().with_context(skip_relation_audit=True).write({"child_id": latest.id})
            updated += 1
        return updated

    def action_sync_cad_bom_to_mrp(self):
        """Tự động hóa 1-Click: Từ Cụm Assembly CAD (3D) đồng bộ toàn bộ Part/Assembly thành
        Sản phẩm (product.product) và dựng cây định mức vật tư (mrp.bom & mrp.bom.line).
        - Kiểm tra điều kiện Cụm lắp ráp 3D và quan hệ chi tiết con.
        - Khởi tạo Sản phẩm cha và BOM Header (mrp.bom) có source_id trỏ về Assembly CAD.
        - Bóc tách toàn bộ chi tiết con, khởi tạo linh kiện con, gom nhóm số lượng.
        - Dọn sạch dòng BoM cũ (tránh trùng lặp khi đồng bộ lại) và tạo các mrp.bom.line mới.
        - Ghi nhận Audit Trail vào Chatter và mở Form view của BOM vừa tạo.
        """
        self.ensure_one()

        # 1. Kiểm tra điều kiện tài liệu CAD
        if self.document_type != "3d":
            raise UserError(_(
                "Tính năng Đồng bộ BOM sang Sản xuất chỉ áp dụng cho tài liệu Mô hình 3D (Assembly/Part).\n"
                "Tài liệu '%s' có kiểu là: %s."
            ) % (self.name or self.engineering_code, self.document_type))

        self._refresh_child_revisions_for_bom()

        # Lấy các quan hệ chi tiết con (loại bỏ quan hệ bản vẽ 2D LyTree và self-reference)
        child_relations = self.child_relation_ids.filtered(
            lambda r: r.link_kind != "LyTree" and r.child_id and r.child_id.id != self.id
        )
        if not child_relations:
            raise UserError(_(
                "Tài liệu Cụm lắp ráp '%s' hiện chưa có chi tiết con nào trong cây cấu trúc (Child Documents).\n"
                "Vui lòng kiểm tra lại cấu trúc tham chiếu CAD trước khi đồng bộ BOM."
            ) % (self.name or self.engineering_code))

        # 2. Khởi tạo / Lấy Sản phẩm đại diện Cụm cha
        # A newly mapped parent needs to remain editable until its BOM is reviewed.
        parent_product = self._get_or_create_related_product(keep_draft=True)

        components = {}
        for rel in child_relations:
            child_doc = rel.child_id
            if not child_doc.exists():
                continue
            child_prod = child_doc._get_or_create_related_product()
            if child_prod.id not in components:
                components[child_prod.id] = {"product": child_prod, "source_doc": child_doc, "qty": 1}
            else:
                components[child_prod.id]["qty"] += 1
        if not components:
            raise UserError(_("Không tìm thấy linh kiện con hợp lệ để tạo Định mức vật tư (BOM)."))

        # 3. Tìm hoặc Tạo mới BOM Header (mrp.bom)
        Bom = self.env["mrp.bom"].sudo()
        product_domain = [("product_id", "=", parent_product.id), ("type", "=", "normal")]
        source_domain = [("source_id", "=", self.id)]
        existing_boms = Bom.search(product_domain + source_domain, order="id desc")
        previous_bom = existing_boms[:1]
        target_sources = {item["source_doc"].id: item["product"].id for item in components.values()}
        bom = existing_boms.filtered(lambda candidate: {
            line.source_id.id: line.product_id.id for line in candidate.bom_line_ids if line.source_id
        } == target_sources)[:1]
        if not bom and not previous_bom:
            bom = Bom.search(product_domain + [("source_id", "=", False)], limit=1)
        # Use quantities recorded for this CAD source when replacing a BOM
        # that was mapped to the wrong parent revision. Leave that BOM intact.
        legacy_bom = previous_bom or Bom.search(source_domain + [
            ("product_id", "!=", parent_product.id), ("type", "=", "normal"),
            ("engineering_revision", "!=", self.engineering_revision),
        ], limit=1) if not bom else Bom.browse()

        bom_vals = {
            "product_tmpl_id": parent_product.product_tmpl_id.id,
            "product_id": parent_product.id,
            "product_qty": max(1, int(round(legacy_bom.product_qty))) if legacy_bom else 1,
            "type": "normal",
            "source_id": self.id,
            "code": (f"{self.engineering_code or self.name}/BOM-{len(existing_boms) + 1}"
                     if previous_bom and not bom else self.engineering_code or self.name),
        }
        if previous_bom and not bom:
            # Odoo chooses the lower sequence first for the same finished product.
            bom_vals["sequence"] = previous_bom.sequence - 1
        if not bom:
            bom = Bom.create(bom_vals)
        else:
            update_vals = {}
            if not bom.source_id:
                update_vals["source_id"] = self.id
            if not bom.product_id:
                update_vals["product_id"] = parent_product.id
            if update_vals:
                bom.write(update_vals)

        # 5. Cập nhật các dòng định mức (mrp.bom.line):
        # Thu thập các dòng BOM hiện có để bảo toàn số lượng thực tế đã được xác định trước đó
        # (ví dụ: số lượng chính xác 4 bulông, 2 thanh giằng do SolidWorks Add-in Check-in đẩy lên).
        existing_lines_by_prod = {}
        existing_lines_by_source = {}
        for line in bom.bom_line_ids:
            if line.product_id:
                existing_lines_by_prod[line.product_id.id] = line
            if line.source_id:
                existing_lines_by_source[line.source_id.id] = line
        legacy_lines_by_source = {line.source_id.id: line for line in legacy_bom.bom_line_ids if line.source_id}
        legacy_lines_by_code = {
            line.source_id.engineering_code: line for line in legacy_bom.bom_line_ids
            if line.source_id and line.source_id.engineering_code
        }

        BomLine = self.env["mrp.bom.line"].sudo().with_context(skip_line_audit=True)
        active_line_ids = set()

        for item in components.values():
            child_prod = item["product"]
            child_doc = item["source_doc"]

            # Ưu tiên tìm dòng BOM đã có sẵn theo sản phẩm hoặc tài liệu nguồn CAD
            existing_line = existing_lines_by_prod.get(child_prod.id) or existing_lines_by_source.get(child_doc.id)

            if existing_line and existing_line.exists():
                # Bảo toàn số lượng thực tế đã có từ trước dưới dạng số nguyên
                # Chỉ lấy số lượng mặc định 1 nếu số lượng cũ không hợp lệ hoặc <= 0
                raw_qty = existing_line.product_qty if existing_line.product_qty > 0 else item["qty"]
                preserved_qty = max(1, int(round(raw_qty)))
                vals_to_update = {}
                if existing_line.product_id.id != child_prod.id:
                    vals_to_update["product_id"] = child_prod.id
                if not existing_line.source_id or existing_line.source_id.id != child_doc.id:
                    vals_to_update["source_id"] = child_doc.id
                if existing_line.product_qty != preserved_qty:
                    vals_to_update["product_qty"] = preserved_qty
                if vals_to_update:
                    existing_line.with_context(skip_line_audit=True).write(vals_to_update)
                active_line_ids.add(existing_line.id)
            else:
                # Chi tiết con mới được bổ sung vào cây CAD: tạo mới dòng định mức
                legacy_line = legacy_lines_by_source.get(child_doc.id) or legacy_lines_by_code.get(child_doc.engineering_code)
                line_vals = {
                    "bom_id": bom.id,
                    "product_id": child_prod.id,
                    "product_qty": max(1, int(round(legacy_line.product_qty)))
                    if legacy_line and legacy_line.product_qty > 0 else item["qty"],
                    "source_id": child_doc.id,
                    "type": "normal",
                }
                if legacy_line:
                    line_vals.update(itemnum=legacy_line.itemnum, itemlbl=legacy_line.itemlbl, sequence=legacy_line.sequence)
                if hasattr(BomLine, "uom_id"):
                    line_vals["uom_id"] = child_prod.uom_id.id
                new_line = BomLine.create(line_vals)
                active_line_ids.add(new_line.id)

        # Dọn dẹp các dòng BOM cũ không còn tồn tại trong cấu trúc CAD hiện tại (kèm cờ skip_line_audit chống spam log)
        obsolete_lines = bom.bom_line_ids.filtered(lambda l: l.id not in active_line_ids)
        if obsolete_lines:
            obsolete_lines.with_context(skip_line_audit=True).unlink()

        # 6. Ghi nhận Audit Trail vào Chatter của cả ir.attachment và mrp.bom
        summary_msg = Markup(_(
            "<p>"
            "<strong>Đồng bộ thành công Định mức vật tư BOM từ bản vẽ CAD</strong><br/>"
            "Mã BOM: <strong>%s</strong> (ID: %s)<br/>"
            "Sản phẩm Cụm cha: <strong>[%s] %s</strong><br/>"
            "Tổng số lượng linh kiện con: <strong>%s</strong> loại chi tiết "
            "(Đã bảo toàn số lượng thực tế từ SolidWorks CAD / BOM)."
            "</p>"
        )) % (
            bom.display_name or bom.code or str(bom.id),
            bom.id,
            parent_product.default_code or '',
            parent_product.name,
            len(components)
        )
        self.sudo().message_post(body=summary_msg)
        bom.sudo().message_post(body=summary_msg)

        # 7. Mở trực tiếp Form view của BOM vừa tạo
        return {
            "type": "ir.actions.act_window",
            "name": _("Định mức vật tư (BOM)"),
            "res_model": "mrp.bom",
            "view_mode": "form",
            "res_id": bom.id,
            "target": "current",
        }

    def action_view_linked_products(self):
        """Mở xem Form/Tree của sản phẩm (product.product) liên kết với tài liệu CAD này.
        Nếu tài liệu chưa liên kết sản phẩm, tự động tạo/liên kết sản phẩm tương ứng.
        """
        self.ensure_one()
        if not self.linkedcomponents:
            self._get_or_create_related_product()

        products = self.linkedcomponents
        action = {
            "type": "ir.actions.act_window",
            "name": _("Sản phẩm linh kiện kỹ thuật"),
            "res_model": "product.product",
            "target": "current",
        }
        if len(products) == 1:
            action.update({
                "view_mode": "form",
                "res_id": products.id,
            })
        else:
            action.update({
                "view_mode": "list,form",
                "domain": [("id", "in", products.ids)],
            })
        return action

    def action_view_mrp_boms(self):
        """Mở xem Định mức vật tư (mrp.bom) liên kết với tài liệu CAD này.
        Nếu tài liệu là Cụm 3D có chi tiết con và chưa có BOM, tự động kích hoạt đồng bộ BOM.
        """
        self.ensure_one()
        boms = self._get_related_boms()
        if not boms:
            if self.document_type == "3d" and self.child_relation_ids.filtered(lambda r: r.link_kind != 'LyTree' and r.child_id and r.child_id.id != self.id):
                return self.action_sync_cad_bom_to_mrp()
            else:
                raise UserError(_("Tài liệu '%s' hiện chưa có Định mức vật tư (BOM) nào được liên kết.") % (self.name or self.engineering_code))

        action = {
            "type": "ir.actions.act_window",
            "name": _("Định mức vật tư (BOM)"),
            "res_model": "mrp.bom",
            "target": "current",
        }
        if len(boms) == 1:
            action.update({
                "view_mode": "form",
                "res_id": boms.id,
            })
        else:
            action.update({
                "view_mode": "list,form",
                "domain": [("id", "in", boms.ids)],
            })
        return action

    # =========================================================================
    # 9. KẾ THỪA QUAN HỆ THAM CHIẾU PART CON KHI NÂNG REVISION CHO ASSEMBLY
    # =========================================================================
    def _inherit_child_relations_from_revision(self, old_doc):
        """Copy links to the new revision and resolve existing newer 3D children."""
        self.ensure_one()
        if not old_doc or not old_doc.exists() or old_doc.id == self.id:
            return 0

        Rel = self.env["ir.attachment.relation"].sudo()
        old_rels = Rel.search([
            ("parent_id", "=", old_doc.id),
            ("link_kind", "in", ["HiTree", "RfTree", "LyTree"]),
        ])
        if not old_rels:
            return 0

        existing_rels = Rel.search([("parent_id", "=", self.id)])
        existing_links = {
            (r.child_id.id, r.link_kind): r
            for r in existing_rels
            if r.child_id
        }
        scheduled_keys = set(existing_links)

        vals_list = []
        for rel in old_rels:
            child = self._latest_assembly_child_revision(rel.child_id.with_env(self.env), rel.link_kind)
            if not child or child.id == self.id:
                continue
            key = (child.id, rel.link_kind)
            copied_link = existing_links.get((rel.child_id.id, rel.link_kind))
            if copied_link and child != rel.child_id:
                copied_link = copied_link.with_context(skip_relation_audit=True)
                if key in scheduled_keys:
                    copied_link.unlink()
                else:
                    copied_link.write({"child_id": child.id})
                    scheduled_keys.add(key)
                continue
            if key in scheduled_keys:
                continue
            scheduled_keys.add(key)
            vals_list.append({
                "parent_id": self.id,
                "child_id": child.id,
                "configuration": rel.configuration,
                "link_kind": rel.link_kind,
            })

        if vals_list:
            Rel.with_context(skip_relation_audit=True).create(vals_list)
            old_rev_display = old_doc.engineering_revision if old_doc.engineering_revision is not False else 0
            self.sudo().message_post(
                body=Markup(
                    '<p style="margin-bottom: 2px;">'
                    'Đã kế thừa <strong>%(count)s</strong> liên kết tài liệu tham chiếu từ Revision <strong>%(old_rev)s</strong> '
                    '(dùng Revision chi tiết con mới hơn nếu có).'
                    '</p>'
                ) % {
                    "count": len(vals_list),
                    "old_rev": old_rev_display,
                }
            )
        return len(vals_list)

    @api.model
    def NewRevision(self, docId=None, newBomDocumentRevision=True):
        """Kế thừa NewRevision của OdooPLM:
        - Giữ nguyên khả năng gọi trên singleton (docId=None) và legacy RPC (docId).
        - Kế thừa toàn bộ quan hệ tham chiếu con từ bản Revision cũ sang bản mới (không tăng Rev Part con).
        - Đảm bảo key_holder_id trên Revision mới ở trạng thái tự do (False).
        """
        if docId is None:
            self.ensure_one()
            docId = self.id

        if isinstance(docId, (list, tuple)):
            source_id = docId[0] if docId else False
        else:
            source_id = docId

        old_doc = self.browse(source_id) if source_id else self.browse()
        if old_doc and old_doc.exists():
            latest_ids = self.GetLatestIds([(old_doc.engineering_code, old_doc.engineering_revision, False)])
            if latest_ids:
                old_doc = self.browse(latest_ids[0])

        res = super().NewRevision(docId, newBomDocumentRevision)
        new_id = res[0] if isinstance(res, (list, tuple)) and res else False
        if new_id:
            new_doc = self.browse(new_id)
            if new_doc.exists():
                if new_doc.key_holder_id and not new_doc._plm_checkouts():
                    new_doc.sudo().with_context(
                        skip_released_freeze=True,
                        skip_key_holder_check=True,
                        odooPLM=False,
                    ).write({"key_holder_id": False})
                if old_doc and old_doc.exists() and old_doc.id != new_doc.id:
                    new_doc._inherit_child_relations_from_revision(old_doc)
        return res

    def _new_version(self, extra_values=None):
        """Kế thừa _new_version (dùng bởi new_version / quy trình ECO của tdb_custom_plm):
        Đảm bảo kế thừa quan hệ tham chiếu con và làm sạch key_holder_id trên Revision mới.
        """
        self.ensure_one()
        revision_copy = self.with_context(_plm_revision_relation_copy=(_COPY_REVISION_RELATIONS, self.id))
        obj_new = super(IrAttachment, revision_copy)._new_version(extra_values=extra_values).with_env(self.env)
        if obj_new and obj_new.exists():
            if obj_new.key_holder_id and not obj_new._plm_checkouts():
                obj_new.sudo().with_context(
                    skip_released_freeze=True,
                    skip_key_holder_check=True,
                    odooPLM=False,
                ).write({"key_holder_id": False})
            if self.id != obj_new.id:
                obj_new._inherit_child_relations_from_revision(self)
        return obj_new

    def _mark_workflow_release_now(self):
        previous = self.filtered(lambda doc: doc.is_plm and doc.engineering_state == "undermodify")
        if previous:
            previous.engineering_writable = False
        return super(IrAttachment, self - previous)._mark_workflow_release_now()
