<template>
  <div class="assetx-page">
    <div class="assetx-page-header">
      <div>
        <h1 class="assetx-page-title">资产调拨、处置与集团审批</h1>
        <p class="assetx-page-subtitle">
          SHA-256 快照一致性审批、SoD 异人复核拦截（ASSETX_SOD_VIOLATION）与强制实物交接/处置回执结案门禁
        </p>
      </div>
    </div>

    <section class="assetx-card">
      <el-tabs v-model="activeTab">
        <!-- ================= TAB 1: TRANSFERS ================= -->
        <el-tab-pane label="跨部门资产调拨 (Transfers)" name="transfers">
          <div class="assetx-toolbar">
            <el-select
              v-model="transferStatusFilter"
              clearable
              placeholder="调拨单状态"
              style="width: 165px"
              @change="loadTransfers"
            >
              <el-option label="草稿 (DRAFT)" value="DRAFT" />
              <el-option label="待审批 (PENDING_APPROVAL)" value="PENDING_APPROVAL" />
              <el-option label="已批准 (APPROVED)" value="APPROVED" />
              <el-option label="已驳回 (REJECTED)" value="REJECTED" />
              <el-option label="已结案 (COMPLETED)" value="COMPLETED" />
            </el-select>
            <el-button :loading="loadingTransfers" @click="loadTransfers">刷新</el-button>
            <el-button
              type="primary"
              :disabled="!auth.canWrite('assetx:transfer:manage')"
              data-testid="create-transfer-btn"
              @click="openCreateTransferDialog"
            >
              + 新建调拨单
            </el-button>
          </div>

          <el-alert
            v-if="transferError"
            type="error"
            :title="transferError"
            show-icon
            :closable="false"
            style="margin-bottom: 12px"
          />

          <div class="assetx-table-scroll">
            <el-table :data="transfers" v-loading="loadingTransfers" stripe border empty-text="暂无跨部门资产调拨单">
              <el-table-column label="调拨单号" min-width="145">
                <template #default="{ row }">
                  <span class="assetx-mono" style="font-weight: 600">{{ row.transfer_number }}</span>
                </template>
              </el-table-column>
              <el-table-column label="资产编号" min-width="125">
                <template #default="{ row }">
                  <span class="assetx-mono">{{ row.asset_code }}</span>
                </template>
              </el-table-column>
              <el-table-column label="调出 -> 调入部门" min-width="155">
                <template #default="{ row }">
                  <span class="assetx-mono">{{ row.from_department }} → {{ row.to_department }}</span>
                </template>
              </el-table-column>
              <el-table-column label="快照净值" min-width="135" align="right">
                <template #default="{ row }">
                  <span class="assetx-mono">{{ formatCurrencyAmount(row.currency, row.asset_nbv_snapshot) }}</span>
                </template>
              </el-table-column>
              <el-table-column label="集团审批 / 回执" width="145">
                <template #default="{ row }">
                  <div style="display: flex; gap: 4px; flex-wrap: wrap">
                    <el-tag v-if="row.requires_group_approval" size="small" type="warning" effect="plain">需集团审批</el-tag>
                    <el-tag size="small" :type="row.handover_receipt_verified ? 'success' : 'info'" effect="plain">
                      {{ row.handover_receipt_verified ? '回执已核验' : '无回执' }}
                    </el-tag>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="128">
                <template #default="{ row }">
                  <el-tag :type="orderStatusTag(row.status)" size="small" effect="dark">{{ orderStatusLabel(row.status) }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="120" fixed="right">
                <template #default="{ row }">
                  <el-button
                    size="small"
                    link
                    type="primary"
                    :data-testid="`open-transfer-${row.transfer_number}`"
                    @click="openTransferDrawer(row)"
                  >
                    办理 / 详情
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-tab-pane>

        <!-- ================= TAB 2: DISPOSALS ================= -->
        <el-tab-pane label="资产处置与报废 (Disposals)" name="disposals">
          <div class="assetx-toolbar">
            <el-select
              v-model="disposalStatusFilter"
              clearable
              placeholder="处置单状态"
              style="width: 165px"
              @change="loadDisposals"
            >
              <el-option label="草稿 (DRAFT)" value="DRAFT" />
              <el-option label="待审批 (PENDING_APPROVAL)" value="PENDING_APPROVAL" />
              <el-option label="已批准 (APPROVED)" value="APPROVED" />
              <el-option label="已驳回 (REJECTED)" value="REJECTED" />
              <el-option label="已结案 (COMPLETED)" value="COMPLETED" />
            </el-select>
            <el-button :loading="loadingDisposals" @click="loadDisposals">刷新</el-button>
            <el-button
              type="primary"
              :disabled="!auth.canWrite('assetx:disposal:manage')"
              data-testid="create-disposal-btn"
              @click="openCreateDisposalDialog"
            >
              + 新建处置报废单
            </el-button>
          </div>

          <el-alert
            v-if="disposalError"
            type="error"
            :title="disposalError"
            show-icon
            :closable="false"
            style="margin-bottom: 12px"
          />

          <div class="assetx-table-scroll">
            <el-table :data="disposals" v-loading="loadingDisposals" stripe border empty-text="暂无资产处置报废单">
              <el-table-column label="处置单号" min-width="145">
                <template #default="{ row }">
                  <span class="assetx-mono" style="font-weight: 600">{{ row.disposal_number }}</span>
                </template>
              </el-table-column>
              <el-table-column label="资产 / 处置类型" min-width="150">
                <template #default="{ row }">
                  <span class="assetx-mono">{{ row.asset_code }}</span>
                  <el-tag size="small" type="info" effect="plain" style="margin-left: 6px">{{ row.disposal_type }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="处置收益 / 损益" min-width="180" align="right">
                <template #default="{ row }">
                  <div class="assetx-mono">{{ formatCurrencyAmount(row.currency, row.proceeds_amount) }}</div>
                  <div class="assetx-mono" style="font-size: 11px; color: #64748b">
                    损益: {{ formatCurrencyAmount(row.currency, row.gain_loss_amount) }}
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="处置回执" width="115">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.disposal_receipt_verified ? 'success' : 'info'" effect="plain">
                    {{ row.disposal_receipt_verified ? '回执已核验' : '无回执' }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="128">
                <template #default="{ row }">
                  <el-tag :type="orderStatusTag(row.status)" size="small" effect="dark">{{ orderStatusLabel(row.status) }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="120" fixed="right">
                <template #default="{ row }">
                  <el-button
                    size="small"
                    link
                    type="primary"
                    :data-testid="`open-disposal-${row.disposal_number}`"
                    @click="openDisposalDrawer(row)"
                  >
                    办理 / 详情
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-tab-pane>
      </el-tabs>
    </section>

    <!-- Create Transfer Dialog -->
    <el-dialog v-model="createTransferVisible" title="新建跨部门资产调拨单" width="520px" destroy-on-close>
      <el-form :model="transferForm" label-position="top">
        <el-form-item label="调拨单号 (transfer_number)" required>
          <el-input v-model="transferForm.transfer_number" placeholder="例如：TR-2026-001" data-testid="transfer-number-input" />
        </el-form-item>
        <el-form-item label="调拨资产（仅限非报废在役资产）" required>
          <el-select v-model="transferForm.asset_id" filterable style="width: 100%" placeholder="选择资产" data-testid="transfer-asset-select">
            <el-option
              v-for="a in activeAssets"
              :key="a.id"
              :label="`${a.asset_code} · ${a.asset_name} (${a.department_code}, NBV ${formatCurrencyAmount(a.currency, a.net_book_value)})`"
              :value="a.id"
            />
          </el-select>
        </el-form-item>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
          <el-form-item label="调入部门编码" required>
            <el-input v-model="transferForm.to_department" placeholder="例如：MFG-02" data-testid="transfer-dept-input" />
          </el-form-item>
          <el-form-item label="调入保管人">
            <el-input v-model="transferForm.to_custodian" placeholder="可选" />
          </el-form-item>
        </div>
        <el-form-item label="调拨原因">
          <el-input v-model="transferForm.reason" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="transferForm.force_group_approval" data-testid="transfer-force-approval">
            强制走集团审批中心（高价值资产自动触发）
          </el-checkbox>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createTransferVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-testid="submit-create-transfer" @click="submitCreateTransfer">
          创建调拨草稿
        </el-button>
      </template>
    </el-dialog>

    <!-- Create Disposal Dialog -->
    <el-dialog v-model="createDisposalVisible" title="新建资产处置报废单" width="520px" destroy-on-close>
      <el-form :model="disposalForm" label-position="top">
        <el-form-item label="处置单号 (disposal_number)" required>
          <el-input v-model="disposalForm.disposal_number" placeholder="例如：DSP-2026-001" data-testid="disposal-number-input" />
        </el-form-item>
        <el-form-item label="待处置资产" required>
          <el-select v-model="disposalForm.asset_id" filterable style="width: 100%" placeholder="选择资产" data-testid="disposal-asset-select">
            <el-option
              v-for="a in activeAssets"
              :key="a.id"
              :label="`${a.asset_code} · ${a.asset_name} (NBV ${formatCurrencyAmount(a.currency, a.net_book_value)})`"
              :value="a.id"
            />
          </el-select>
        </el-form-item>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
          <el-form-item label="处置类型">
            <el-select v-model="disposalForm.disposal_type" style="width: 100%">
              <el-option label="报废 (SCRAP)" value="SCRAP" />
              <el-option label="出售 (SALE)" value="SALE" />
              <el-option label="核销 (WRITE_OFF)" value="WRITE_OFF" />
            </el-select>
          </el-form-item>
          <el-form-item label="处置残值/出售收益">
            <el-input v-model="disposalForm.proceeds_amount" placeholder="0.00" />
          </el-form-item>
        </div>
        <el-form-item label="处置原因" required>
          <el-input v-model="disposalForm.disposal_reason" type="textarea" :rows="2" placeholder="例如：设备老化达到使用寿命" data-testid="disposal-reason-input" />
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="disposalForm.requires_group_approval" data-testid="disposal-requires-approval">
            需要集团审批（默认开启；关闭则提交后直接进入 APPROVED）
          </el-checkbox>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDisposalVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-testid="submit-create-disposal" @click="submitCreateDisposal">
          创建处置草稿
        </el-button>
      </template>
    </el-dialog>

    <!-- Transfer Detail & Lifecycle Drawer -->
    <el-drawer
      v-model="transferDrawer.visible.value"
      title="跨部门资产调拨办理详情"
      size="560px"
      @close="transferDrawer.close()"
    >
      <div v-loading="transferDrawer.loading.value">
        <el-alert
          v-if="transferDrawer.errorMessage.value"
          type="error"
          :title="transferDrawer.errorMessage.value"
          show-icon
          :closable="false"
        />
        <template v-else-if="transferDrawer.data.value">
          <el-descriptions :column="2" border size="small" style="margin-bottom: 14px">
            <el-descriptions-item label="调拨单号">
              <span class="assetx-mono">{{ transferDrawer.data.value.transfer_number }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="当前状态">
              <el-tag :type="orderStatusTag(transferDrawer.data.value.status)" size="small" effect="dark">
                {{ orderStatusLabel(transferDrawer.data.value.status) }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="资产编号">
              <span class="assetx-mono">{{ transferDrawer.data.value.asset_code }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="快照净值">
              <span class="assetx-mono">
                {{ formatCurrencyAmount(transferDrawer.data.value.currency, transferDrawer.data.value.asset_nbv_snapshot) }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="部门流向" :span="2">
              <span class="assetx-mono">
                {{ transferDrawer.data.value.from_department }} → {{ transferDrawer.data.value.to_department }}
              </span>
            </el-descriptions-item>
          </el-descriptions>

          <!-- DRAFT -> Submit -->
          <div v-if="transferDrawer.data.value.status === 'DRAFT'" style="margin-bottom: 14px">
            <el-button
              type="primary"
              :loading="submitting"
              :disabled="!auth.canWrite('assetx:transfer:manage')"
              data-testid="submit-transfer-btn"
              @click="handleSubmitTransfer(transferDrawer.data.value)"
            >
              提交调拨单
            </el-button>
          </div>

          <!-- PENDING_APPROVAL: SHA-256 Snapshot + SoD Interception -->
          <div v-if="transferDrawer.data.value.status === 'PENDING_APPROVAL'" class="assetx-panel-box">
            <h4 class="assetx-section-title">集团审批快照（SHA-256 一致性校验）</h4>
            <div class="assetx-sha-box" data-testid="transfer-snapshot-sha256">
              {{ transferDrawer.data.value.approval_snapshot_sha256 || '—' }}
            </div>

            <el-alert
              v-if="transferSelfApprovalBlocked"
              type="error"
              show-icon
              :closable="false"
              style="margin-top: 10px"
              data-testid="transfer-sod-block"
              title="ASSETX_SOD_VIOLATION（职责分离拦截）：当前登录用户为该调拨单创建人或提交人，前端与后端均严禁自审，请切换其他审批人账号复核。"
            />

            <div style="display: flex; gap: 10px; margin-top: 12px">
              <el-button
                type="success"
                :disabled="!auth.canWrite('assetx:transfer:approve') || transferSelfApprovalBlocked"
                data-testid="transfer-approve-btn"
                @click="openApprovalModal('transfer', transferDrawer.data.value.id, transferDrawer.data.value.transfer_number, transferDrawer.data.value.approval_snapshot_sha256 || '', 'APPROVED')"
              >
                核验快照并批准
              </el-button>
              <el-button
                type="danger"
                plain
                :disabled="!auth.canWrite('assetx:transfer:approve') || transferSelfApprovalBlocked"
                data-testid="transfer-reject-btn"
                @click="openApprovalModal('transfer', transferDrawer.data.value.id, transferDrawer.data.value.transfer_number, transferDrawer.data.value.approval_snapshot_sha256 || '', 'REJECTED')"
              >
                驳回申请
              </el-button>
            </div>
          </div>

          <!-- APPROVED: Mandatory Physical Handover Receipt Gate -->
          <div v-if="transferDrawer.data.value.status === 'APPROVED'" class="assetx-panel-box">
            <h4 class="assetx-section-title">实物交接回执核验与结案门禁</h4>

            <el-alert
              v-if="!transferDrawer.data.value.handover_receipt_verified"
              type="warning"
              show-icon
              :closable="false"
              style="margin-bottom: 12px"
              data-testid="transfer-receipt-required-alert"
              title="ASSETX_HANDOVER_RECEIPT_REQUIRED：未挂载已核验的实物交接回执（回执编号 + 64 位 SHA-256 摘要），禁止结案！"
            />

            <div v-if="transferDrawer.data.value.handover_receipt_verified" style="margin-bottom: 12px">
              <el-tag type="success" effect="dark" style="margin-bottom: 6px">实物交接回执已核验</el-tag>
              <div class="assetx-sha-box">
                回执编号: {{ transferDrawer.data.value.handover_receipt_ref }}<br />
                SHA-256: {{ transferDrawer.data.value.handover_receipt_sha256 }}
              </div>
            </div>

            <el-form v-else label-position="top" size="small">
              <el-form-item label="交接回执编号 (receipt_ref)" required>
                <el-input v-model="receiptForm.receipt_ref" placeholder="如 HND-RCPT-2026-01" data-testid="transfer-receipt-ref" />
              </el-form-item>
              <el-form-item label="回执文件 SHA-256（64 位十六进制）" required>
                <el-input v-model="receiptForm.receipt_sha256" placeholder="64 位 hex 摘要" data-testid="transfer-receipt-sha" />
              </el-form-item>
              <el-button
                type="primary"
                size="small"
                :loading="submitting"
                :disabled="!auth.canWrite('assetx:transfer:manage')"
                data-testid="attach-transfer-receipt-btn"
                @click="handleAttachTransferReceipt(transferDrawer.data.value)"
              >
                登记并核验交接回执
              </el-button>
            </el-form>

            <div style="margin-top: 14px; padding-top: 12px; border-top: 1px solid #e2e8f0">
              <el-input
                v-model="completionNotes"
                placeholder="结案说明（可选）"
                size="small"
                style="margin-bottom: 8px"
              />
              <el-button
                type="success"
                :loading="submitting"
                :disabled="!auth.canWrite('assetx:transfer:manage') || !transferDrawer.data.value.handover_receipt_verified"
                data-testid="complete-transfer-btn"
                @click="handleCompleteTransfer(transferDrawer.data.value)"
              >
                结案完成调拨
              </el-button>
            </div>
          </div>
        </template>
      </div>
    </el-drawer>

    <!-- Disposal Detail & Lifecycle Drawer -->
    <el-drawer
      v-model="disposalDrawer.visible.value"
      title="资产处置报废办理详情"
      size="560px"
      @close="disposalDrawer.close()"
    >
      <div v-loading="disposalDrawer.loading.value">
        <el-alert
          v-if="disposalDrawer.errorMessage.value"
          type="error"
          :title="disposalDrawer.errorMessage.value"
          show-icon
          :closable="false"
        />
        <template v-else-if="disposalDrawer.data.value">
          <el-descriptions :column="2" border size="small" style="margin-bottom: 14px">
            <el-descriptions-item label="处置单号">
              <span class="assetx-mono">{{ disposalDrawer.data.value.disposal_number }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="当前状态">
              <el-tag :type="orderStatusTag(disposalDrawer.data.value.status)" size="small" effect="dark">
                {{ orderStatusLabel(disposalDrawer.data.value.status) }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="资产编号">
              <span class="assetx-mono">{{ disposalDrawer.data.value.asset_code }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="处置类型">
              {{ disposalDrawer.data.value.disposal_type }}
            </el-descriptions-item>
            <el-descriptions-item label="处置前净值">
              <span class="assetx-mono">
                {{ formatCurrencyAmount(disposalDrawer.data.value.currency, disposalDrawer.data.value.net_book_value_snapshot) }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="处置收益 / 损益">
              <span class="assetx-mono">
                {{ formatCurrencyAmount(disposalDrawer.data.value.currency, disposalDrawer.data.value.proceeds_amount) }}
                （损益 {{ formatCurrencyAmount(disposalDrawer.data.value.currency, disposalDrawer.data.value.gain_loss_amount) }}）
              </span>
            </el-descriptions-item>
          </el-descriptions>

          <!-- DRAFT -> Submit -->
          <div v-if="disposalDrawer.data.value.status === 'DRAFT'" style="margin-bottom: 14px">
            <el-button
              type="primary"
              :loading="submitting"
              :disabled="!auth.canWrite('assetx:disposal:manage')"
              data-testid="submit-disposal-btn"
              @click="handleSubmitDisposal(disposalDrawer.data.value)"
            >
              提交处置报废单
            </el-button>
          </div>

          <!-- PENDING_APPROVAL -->
          <div v-if="disposalDrawer.data.value.status === 'PENDING_APPROVAL'" class="assetx-panel-box">
            <h4 class="assetx-section-title">集团审批快照（SHA-256 一致性校验）</h4>
            <div class="assetx-sha-box" data-testid="disposal-snapshot-sha256">
              {{ disposalDrawer.data.value.approval_snapshot_sha256 || '—' }}
            </div>

            <el-alert
              v-if="disposalSelfApprovalBlocked"
              type="error"
              show-icon
              :closable="false"
              style="margin-top: 10px"
              data-testid="disposal-sod-block"
              title="ASSETX_SOD_VIOLATION（职责分离拦截）：当前登录用户为该处置单创建人或提交人，禁止自审，请切换其他审批人账号复核。"
            />

            <div style="display: flex; gap: 10px; margin-top: 12px">
              <el-button
                type="success"
                :disabled="!auth.canWrite('assetx:disposal:approve') || disposalSelfApprovalBlocked"
                data-testid="disposal-approve-btn"
                @click="openApprovalModal('disposal', disposalDrawer.data.value.id, disposalDrawer.data.value.disposal_number, disposalDrawer.data.value.approval_snapshot_sha256 || '', 'APPROVED')"
              >
                核验快照并批准
              </el-button>
              <el-button
                type="danger"
                plain
                :disabled="!auth.canWrite('assetx:disposal:approve') || disposalSelfApprovalBlocked"
                data-testid="disposal-reject-btn"
                @click="openApprovalModal('disposal', disposalDrawer.data.value.id, disposalDrawer.data.value.disposal_number, disposalDrawer.data.value.approval_snapshot_sha256 || '', 'REJECTED')"
              >
                驳回申请
              </el-button>
            </div>
          </div>

          <!-- APPROVED: Mandatory Physical Disposal Receipt Gate -->
          <div v-if="disposalDrawer.data.value.status === 'APPROVED'" class="assetx-panel-box">
            <h4 class="assetx-section-title">实物处置回执核验与结案门禁</h4>

            <el-alert
              v-if="!disposalDrawer.data.value.disposal_receipt_verified"
              type="warning"
              show-icon
              :closable="false"
              style="margin-bottom: 12px"
              data-testid="disposal-receipt-required-alert"
              title="ASSETX_HANDOVER_RECEIPT_REQUIRED：未挂载已核验的实物处置回执，禁止结案（结案后主资产将永久进入 DISPOSED 终态）！"
            />

            <div v-if="disposalDrawer.data.value.disposal_receipt_verified" style="margin-bottom: 12px">
              <el-tag type="success" effect="dark" style="margin-bottom: 6px">实物处置回执已核验</el-tag>
              <div class="assetx-sha-box">
                回执编号: {{ disposalDrawer.data.value.disposal_receipt_ref }}<br />
                SHA-256: {{ disposalDrawer.data.value.disposal_receipt_sha256 }}
              </div>
            </div>

            <el-form v-else label-position="top" size="small">
              <el-form-item label="处置回执编号 (receipt_ref)" required>
                <el-input v-model="receiptForm.receipt_ref" placeholder="如 DSP-RCPT-2026-01" data-testid="disposal-receipt-ref" />
              </el-form-item>
              <el-form-item label="回执文件 SHA-256（64 位十六进制）" required>
                <el-input v-model="receiptForm.receipt_sha256" placeholder="64 位 hex 摘要" data-testid="disposal-receipt-sha" />
              </el-form-item>
              <el-button
                type="primary"
                size="small"
                :loading="submitting"
                :disabled="!auth.canWrite('assetx:disposal:manage')"
                data-testid="attach-disposal-receipt-btn"
                @click="handleAttachDisposalReceipt(disposalDrawer.data.value)"
              >
                登记并核验处置回执
              </el-button>
            </el-form>

            <div style="margin-top: 14px; padding-top: 12px; border-top: 1px solid #e2e8f0">
              <el-input
                v-model="completionNotes"
                placeholder="处置结案说明（可选）"
                size="small"
                style="margin-bottom: 8px"
              />
              <el-button
                type="danger"
                :loading="submitting"
                :disabled="!auth.canWrite('assetx:disposal:manage') || !disposalDrawer.data.value.disposal_receipt_verified"
                data-testid="complete-disposal-btn"
                @click="handleCompleteDisposal(disposalDrawer.data.value)"
              >
                结案处置（永久锁定资产 DISPOSED）
              </el-button>
            </div>
          </div>
        </template>
      </div>
    </el-drawer>

    <!-- SHA-256 Snapshot Approval Confirmation Modal -->
    <el-dialog v-model="approvalModalVisible" title="SHA-256 快照审批确认" width="520px" destroy-on-close>
      <p style="margin-top: 0; font-size: 13px">
        单据：<strong class="assetx-mono">{{ approvalForm.orderNumber }}</strong> ·
        审批决定：<el-tag :type="approvalForm.decision === 'APPROVED' ? 'success' : 'danger'" size="small">{{ approvalForm.decision }}</el-tag>
      </p>
      <el-form label-position="top">
        <el-form-item label="业务快照 SHA-256（提交审批时冻结，防篡改校验）" required>
          <el-input v-model="approvalForm.expected_snapshot_sha256" readonly class="assetx-mono" />
        </el-form-item>
        <el-form-item label="审批意见">
          <el-input v-model="approvalForm.notes" type="textarea" :rows="2" placeholder="填写复核意见" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="approvalModalVisible = false">取消</el-button>
        <el-button
          :type="approvalForm.decision === 'APPROVED' ? 'success' : 'danger'"
          :loading="submitting"
          data-testid="confirm-approval-modal-btn"
          @click="submitApprovalDecision"
        >
          确认提交审批决定
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  attachDisposalReceiptApi,
  attachTransferReceiptApi,
  completeDisposalApi,
  completeTransferApi,
  createDisposalApi,
  createTransferApi,
  decideDisposalApprovalApi,
  decideTransferApprovalApi,
  getDisposalApi,
  getTransferApi,
  listAssetsApi,
  listDisposalsApi,
  listTransfersApi,
  submitDisposalApi,
  submitTransferApi,
} from '@/api/assetx'
import { extractErrorMessage } from '@/api/client'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import { useAuthStore } from '@/stores/auth'
import type { AssetDisposal, AssetTransfer, DisposalType, EnterpriseAsset, OrderStatus } from '@/types/assetx'
import {
  formatCurrencyAmount,
  isSelfApprovalBlocked,
  isValidNonNegativeDecimalInput,
  isValidSha256Hex,
} from '@/utils/format'

const auth = useAuthStore()

const activeTab = ref<'transfers' | 'disposals'>('transfers')
const assets = ref<EnterpriseAsset[]>([])
const activeAssets = computed(() => assets.value.filter((a) => a.status !== 'DISPOSED'))

const transfers = ref<AssetTransfer[]>([])
const disposals = ref<AssetDisposal[]>([])
const loadingTransfers = ref(false)
const loadingDisposals = ref(false)
const transferError = ref('')
const disposalError = ref('')
const transferStatusFilter = ref('')
const disposalStatusFilter = ref('')
const submitting = ref(false)

function orderStatusLabel(s: OrderStatus | string): string {
  const map: Record<string, string> = {
    DRAFT: '草稿',
    PENDING_APPROVAL: '待集团审批',
    APPROVED: '已批准',
    REJECTED: '已驳回',
    COMPLETED: '已结案',
  }
  return map[s] || s
}

function orderStatusTag(s: OrderStatus | string): 'info' | 'warning' | 'success' | 'danger' {
  if (s === 'PENDING_APPROVAL') return 'warning'
  if (s === 'APPROVED' || s === 'COMPLETED') return 'success'
  if (s === 'REJECTED') return 'danger'
  return 'info'
}

async function loadAssets(): Promise<void> {
  try {
    assets.value = await listAssetsApi({ limit: 500 })
  } catch {
    // Non-blocking for orders list
  }
}

async function loadTransfers(): Promise<void> {
  loadingTransfers.value = true
  transferError.value = ''
  try {
    transfers.value = await listTransfersApi({ status: transferStatusFilter.value || undefined })
  } catch (err) {
    transferError.value = extractErrorMessage(err, '加载调拨单失败')
  } finally {
    loadingTransfers.value = false
  }
}

async function loadDisposals(): Promise<void> {
  loadingDisposals.value = true
  disposalError.value = ''
  try {
    disposals.value = await listDisposalsApi({ status: disposalStatusFilter.value || undefined })
  } catch (err) {
    disposalError.value = extractErrorMessage(err, '加载处置单失败')
  } finally {
    loadingDisposals.value = false
  }
}

// Create Transfer
const createTransferVisible = ref(false)
const transferForm = reactive({
  transfer_number: '',
  asset_id: '',
  to_department: '',
  to_custodian: '',
  reason: '',
  force_group_approval: false,
})

function openCreateTransferDialog(): void {
  transferForm.transfer_number = ''
  transferForm.asset_id = activeAssets.value[0]?.id || ''
  transferForm.to_department = ''
  transferForm.to_custodian = ''
  transferForm.reason = ''
  transferForm.force_group_approval = false
  createTransferVisible.value = true
}

async function submitCreateTransfer(): Promise<void> {
  if (!transferForm.transfer_number.trim() || !transferForm.asset_id || !transferForm.to_department.trim()) {
    ElMessage.warning('请填写调拨单号、选择资产并输入调入部门')
    return
  }
  submitting.value = true
  try {
    await createTransferApi({
      transfer_number: transferForm.transfer_number.trim(),
      asset_id: transferForm.asset_id,
      to_department: transferForm.to_department.trim(),
      to_custodian: transferForm.to_custodian.trim(),
      reason: transferForm.reason.trim(),
      force_group_approval: transferForm.force_group_approval,
    })
    ElMessage.success('调拨单草稿创建成功')
    createTransferVisible.value = false
    await loadTransfers()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建调拨单失败'))
  } finally {
    submitting.value = false
  }
}

// Create Disposal
const createDisposalVisible = ref(false)
const disposalForm = reactive({
  disposal_number: '',
  asset_id: '',
  disposal_type: 'SCRAP' as DisposalType,
  disposal_reason: '',
  proceeds_amount: '0.00',
  requires_group_approval: true,
})

function openCreateDisposalDialog(): void {
  disposalForm.disposal_number = ''
  disposalForm.asset_id = activeAssets.value[0]?.id || ''
  disposalForm.disposal_type = 'SCRAP'
  disposalForm.disposal_reason = ''
  disposalForm.proceeds_amount = '0.00'
  disposalForm.requires_group_approval = true
  createDisposalVisible.value = true
}

async function submitCreateDisposal(): Promise<void> {
  if (!disposalForm.disposal_number.trim() || !disposalForm.asset_id || !disposalForm.disposal_reason.trim()) {
    ElMessage.warning('请填写处置单号、选择资产并填写处置原因')
    return
  }
  if (!isValidNonNegativeDecimalInput(disposalForm.proceeds_amount)) {
    ElMessage.warning('处置收益必须为非负合法数字')
    return
  }
  submitting.value = true
  try {
    await createDisposalApi({
      disposal_number: disposalForm.disposal_number.trim(),
      asset_id: disposalForm.asset_id,
      disposal_type: disposalForm.disposal_type,
      disposal_reason: disposalForm.disposal_reason.trim(),
      proceeds_amount: disposalForm.proceeds_amount.trim(),
      requires_group_approval: disposalForm.requires_group_approval,
    })
    ElMessage.success('处置报废单草稿创建成功')
    createDisposalVisible.value = false
    await loadDisposals()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建处置单失败'))
  } finally {
    submitting.value = false
  }
}

// Drawers & Shared Receipt / Approval State
const transferDrawer = useDrawerGuard<AssetTransfer>()
const disposalDrawer = useDrawerGuard<AssetDisposal>()

const receiptForm = reactive({
  receipt_ref: '',
  receipt_sha256: '',
})
const completionNotes = ref('')

const transferSelfApprovalBlocked = computed(() =>
  isSelfApprovalBlocked(
    auth.profile?.user_id,
    transferDrawer.data.value?.created_by,
    transferDrawer.data.value?.submitted_by
  )
)

const disposalSelfApprovalBlocked = computed(() =>
  isSelfApprovalBlocked(
    auth.profile?.user_id,
    disposalDrawer.data.value?.created_by,
    disposalDrawer.data.value?.submitted_by
  )
)

function openTransferDrawer(row: AssetTransfer): void {
  receiptForm.receipt_ref = ''
  receiptForm.receipt_sha256 = ''
  completionNotes.value = ''
  void transferDrawer.openWith(
    (signal) => getTransferApi(row.id, signal),
    (err) => extractErrorMessage(err, '加载调拨单详情失败')
  )
}

function openDisposalDrawer(row: AssetDisposal): void {
  receiptForm.receipt_ref = ''
  receiptForm.receipt_sha256 = ''
  completionNotes.value = ''
  void disposalDrawer.openWith(
    (signal) => getDisposalApi(row.id, signal),
    (err) => extractErrorMessage(err, '加载处置单详情失败')
  )
}

async function handleSubmitTransfer(tr: AssetTransfer): Promise<void> {
  submitting.value = true
  try {
    const updated = await submitTransferApi(tr.id)
    transferDrawer.data.value = updated
    ElMessage.success(`调拨单已提交，当前状态：${orderStatusLabel(updated.status)}`)
    await loadTransfers()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '提交调拨单失败'))
  } finally {
    submitting.value = false
  }
}

async function handleSubmitDisposal(d: AssetDisposal): Promise<void> {
  submitting.value = true
  try {
    const updated = await submitDisposalApi(d.id)
    disposalDrawer.data.value = updated
    ElMessage.success(`处置单已提交，当前状态：${orderStatusLabel(updated.status)}`)
    await loadDisposals()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '提交处置单失败'))
  } finally {
    submitting.value = false
  }
}

async function handleAttachTransferReceipt(tr: AssetTransfer): Promise<void> {
  if (!receiptForm.receipt_ref.trim() || !isValidSha256Hex(receiptForm.receipt_sha256)) {
    ElMessage.warning('请填写有效回执编号及 64 位十六进制 SHA-256 摘要')
    return
  }
  submitting.value = true
  try {
    const updated = await attachTransferReceiptApi(tr.id, {
      receipt_ref: receiptForm.receipt_ref.trim(),
      receipt_sha256: receiptForm.receipt_sha256.trim().toLowerCase(),
    })
    transferDrawer.data.value = updated
    ElMessage.success('实物交接回执已核验通过')
    await loadTransfers()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '登记交接回执失败'))
  } finally {
    submitting.value = false
  }
}

async function handleAttachDisposalReceipt(d: AssetDisposal): Promise<void> {
  if (!receiptForm.receipt_ref.trim() || !isValidSha256Hex(receiptForm.receipt_sha256)) {
    ElMessage.warning('请填写有效处置回执编号及 64 位十六进制 SHA-256 摘要')
    return
  }
  submitting.value = true
  try {
    const updated = await attachDisposalReceiptApi(d.id, {
      receipt_ref: receiptForm.receipt_ref.trim(),
      receipt_sha256: receiptForm.receipt_sha256.trim().toLowerCase(),
    })
    disposalDrawer.data.value = updated
    ElMessage.success('实物处置回执已核验通过')
    await loadDisposals()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '登记处置回执失败'))
  } finally {
    submitting.value = false
  }
}

async function handleCompleteTransfer(tr: AssetTransfer): Promise<void> {
  submitting.value = true
  try {
    const updated = await completeTransferApi(tr.id, { completion_notes: completionNotes.value.trim() })
    transferDrawer.data.value = updated
    ElMessage.success('调拨单已结案，资产归属部门已同步更新')
    await Promise.all([loadTransfers(), loadAssets()])
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '调拨结案失败'))
  } finally {
    submitting.value = false
  }
}

async function handleCompleteDisposal(d: AssetDisposal): Promise<void> {
  submitting.value = true
  try {
    const updated = await completeDisposalApi(d.id, { completion_notes: completionNotes.value.trim() })
    disposalDrawer.data.value = updated
    ElMessage.success('处置单已结案，主资产已永久锁定为 DISPOSED')
    await Promise.all([loadDisposals(), loadAssets()])
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '处置结案失败'))
  } finally {
    submitting.value = false
  }
}

// SHA-256 Snapshot Approval Modal
const approvalModalVisible = ref(false)
const approvalForm = reactive({
  kind: 'transfer' as 'transfer' | 'disposal',
  id: '',
  orderNumber: '',
  expected_snapshot_sha256: '',
  decision: 'APPROVED' as 'APPROVED' | 'REJECTED',
  notes: '',
})

function openApprovalModal(
  kind: 'transfer' | 'disposal',
  id: string,
  orderNumber: string,
  sha256: string,
  decision: 'APPROVED' | 'REJECTED'
): void {
  approvalForm.kind = kind
  approvalForm.id = id
  approvalForm.orderNumber = orderNumber
  approvalForm.expected_snapshot_sha256 = sha256
  approvalForm.decision = decision
  approvalForm.notes = ''
  approvalModalVisible.value = true
}

async function submitApprovalDecision(): Promise<void> {
  if (!isValidSha256Hex(approvalForm.expected_snapshot_sha256)) {
    ElMessage.warning('审批快照 SHA-256 校验失败，请刷新单据后重试')
    return
  }
  submitting.value = true
  try {
    if (approvalForm.kind === 'transfer') {
      const updated = await decideTransferApprovalApi(approvalForm.id, {
        decision: approvalForm.decision,
        expected_snapshot_sha256: approvalForm.expected_snapshot_sha256,
        notes: approvalForm.notes.trim(),
      })
      transferDrawer.data.value = updated
      await loadTransfers()
    } else {
      const updated = await decideDisposalApprovalApi(approvalForm.id, {
        decision: approvalForm.decision,
        expected_snapshot_sha256: approvalForm.expected_snapshot_sha256,
        notes: approvalForm.notes.trim(),
      })
      disposalDrawer.data.value = updated
      await loadDisposals()
    }
    ElMessage.success(`审批决定（${approvalForm.decision}）已提交`)
    approvalModalVisible.value = false
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '提交审批决定失败'))
  } finally {
    submitting.value = false
  }
}

onMounted(() => {
  void Promise.all([loadAssets(), loadTransfers(), loadDisposals()])
})
</script>

<style scoped>
.assetx-panel-box {
  background: #f8fafc;
  border: 1px solid var(--assetx-border);
  border-radius: 8px;
  padding: 14px;
}
</style>
