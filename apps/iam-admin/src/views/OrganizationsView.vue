<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">组织架构管理</h2>
        <p class="page-subtitle">
          维护当前租户（{{ auth.profile?.tenant_name }}）的多级组织树与物化路径，支持组织节点移动防环检测与子树成员查询
        </p>
      </div>
      <div style="display: flex; gap: 8px; align-items: center">
        <el-checkbox v-model="includeArchived" @change="loadTree">显示已归档节点</el-checkbox>
        <el-button @click="loadTree" icon="Refresh">刷新</el-button>
        <el-button
          v-if="auth.hasPermission('iam:org:manage')"
          type="primary"
          icon="Plus"
          @click="openCreateDialog(null)"
        >
          新增根/子组织
        </el-button>
      </div>
    </div>

    <el-row :gutter="16">
      <el-col :xs="24" :lg="9">
        <div class="eaop-card" v-loading="loadingTree">
          <div style="margin-bottom: 10px; font-weight: 600; font-size: 14px">组织树层级</div>
          <el-tree
            v-if="treeData.length > 0"
            :data="treeData"
            node-key="id"
            default-expand-all
            highlight-current
            :expand-on-click-node="false"
            :props="{ label: 'name', children: 'children' }"
            @node-click="handleSelectNode"
          >
            <template #default="{ data }">
              <div class="tree-node">
                <span>
                  {{ data.name }}
                  <el-tag size="small" type="info" style="margin-left: 6px">
                    {{ ORG_TYPE_LABELS[data.org_type] || data.org_type }}
                  </el-tag>
                  <el-tag v-if="data.status === 'ARCHIVED'" size="small" type="danger" style="margin-left: 4px">
                    已归档
                  </el-tag>
                </span>
                <span class="tree-code">{{ data.org_code }}</span>
              </div>
            </template>
          </el-tree>
          <el-empty v-else description="暂无组织节点" />
        </div>
      </el-col>

      <el-col :xs="24" :lg="15">
        <div class="eaop-card" v-if="selectedNode">
          <div class="detail-head">
            <div>
              <h3 style="margin: 0">{{ selectedNode.name }}</h3>
              <span style="font-size: 12px; color: #64748b">
                编码：{{ selectedNode.org_code }} · 层级深度：L{{ selectedNode.depth }}
              </span>
            </div>
            <div v-if="auth.hasPermission('iam:org:manage')" style="display: flex; gap: 8px">
              <el-button size="small" type="primary" plain @click="openCreateDialog(selectedNode)">新增下级部门</el-button>
              <el-button size="small" @click="openEditDialog(selectedNode)">编辑 / 调整上级</el-button>
              <el-button
                v-if="selectedNode.status === 'ACTIVE'"
                size="small"
                type="danger"
                plain
                @click="handleArchive(selectedNode)"
              >
                归档节点
              </el-button>
            </div>
          </div>

          <el-descriptions :column="2" border size="small" style="margin: 14px 0">
            <el-descriptions-item label="组织类型">
              {{ ORG_TYPE_LABELS[selectedNode.org_type] || selectedNode.org_type }}
            </el-descriptions-item>
            <el-descriptions-item label="运行状态">
              <el-tag size="small" :type="selectedNode.status === 'ACTIVE' ? 'success' : 'danger'">
                {{ selectedNode.status === 'ACTIVE' ? '有效' : '已归档' }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="组织负责人 ID">
              {{ selectedNode.leader_user_id ? formatShortId(selectedNode.leader_user_id) : '未指定' }}
            </el-descriptions-item>
            <el-descriptions-item label="排序权重">{{ selectedNode.sort_order }}</el-descriptions-item>
            <el-descriptions-item label="物化路径（org_path）" :span="2">
              <code style="font-size: 12px">{{ selectedNode.org_path }}</code>
            </el-descriptions-item>
          </el-descriptions>

          <div class="detail-head" style="margin-top: 16px">
            <h4 style="margin: 0">节点成员列表（{{ members.length }} 人）</h4>
            <el-switch v-model="includeChildrenMembers" active-text="包含下级子部门" @change="loadMembers" />
          </div>

          <el-table :data="members" v-loading="loadingMembers" size="small" stripe style="margin-top: 10px">
            <el-table-column prop="display_name" label="姓名" width="120" />
            <el-table-column prop="email" label="邮箱" min-width="180" />
            <el-table-column prop="org_name" label="所在组织" min-width="140" />
            <el-table-column prop="position_title" label="岗位" width="120">
              <template #default="{ row }">{{ row.position_title || '—' }}</template>
            </el-table-column>
            <el-table-column label="主/兼职" width="85">
              <template #default="{ row }">
                <el-tag size="small" :type="row.is_primary ? 'primary' : 'info'">
                  {{ row.is_primary ? '主部门' : '兼职' }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>
        </div>
        <div class="eaop-card" v-else>
          <el-empty description="请在左侧选择组织节点查看详情与成员" />
        </div>
      </el-col>
    </el-row>

    <!-- 新建组织对话框 -->
    <el-dialog v-model="createDialog" title="新增组织节点" width="480px">
      <el-form :model="createForm" label-width="96px">
        <el-form-item label="上级组织">
          <el-select v-model="createForm.parent_id" clearable placeholder="留空则创建根节点" style="width: 100%">
            <el-option v-for="o in flatOrgs" :key="o.id" :label="`${'—'.repeat(o.depth)} ${o.name} (${o.org_code})`" :value="o.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="组织编码" required>
          <el-input v-model.trim="createForm.org_code" placeholder="如 FIN_DEPT" />
        </el-form-item>
        <el-form-item label="组织名称" required>
          <el-input v-model.trim="createForm.name" placeholder="如 财务核算部" />
        </el-form-item>
        <el-form-item label="组织类型">
          <el-select v-model="createForm.org_type" style="width: 100%">
            <el-option v-for="(label, key) in ORG_TYPE_LABELS" :key="key" :label="label" :value="key" />
          </el-select>
        </el-form-item>
        <el-form-item label="排序权重">
          <el-input-number v-model="createForm.sort_order" :min="0" :max="999" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitCreate">确定创建</el-button>
      </template>
    </el-dialog>

    <!-- 编辑组织对话框 -->
    <el-dialog v-model="editDialog" title="编辑组织节点" width="480px">
      <el-form :model="editForm" label-width="96px">
        <el-form-item label="上级组织">
          <el-select v-model="editForm.parent_id" clearable placeholder="保持或调整上级（后端防环校验）" style="width: 100%">
            <el-option
              v-for="o in flatOrgs.filter((x) => x.id !== editForm.id)"
              :key="o.id"
              :label="`${'—'.repeat(o.depth)} ${o.name} (${o.org_code})`"
              :value="o.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="组织名称" required>
          <el-input v-model.trim="editForm.name" />
        </el-form-item>
        <el-form-item label="组织类型">
          <el-select v-model="editForm.org_type" style="width: 100%">
            <el-option v-for="(label, key) in ORG_TYPE_LABELS" :key="key" :label="label" :value="key" />
          </el-select>
        </el-form-item>
        <el-form-item label="排序权重">
          <el-input-number v-model="editForm.sort_order" :min="0" :max="999" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitEdit">保存变更</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { extractErrorMessage } from '@/api/client'
import { archiveOrgApi, createOrgApi, getOrgTreeApi, listOrgMembersApi, updateOrgApi } from '@/api/iam'
import type { OrgMemberItem, OrgUnitNode } from '@/types/iam'
import { formatShortId, ORG_TYPE_LABELS } from '@/utils/format'

const auth = useAuthStore()

const loadingTree = ref(false)
const loadingMembers = ref(false)
const saving = ref(false)
const includeArchived = ref(false)
const includeChildrenMembers = ref(true)
const treeData = ref<OrgUnitNode[]>([])
const selectedNode = ref<OrgUnitNode | null>(null)
const members = ref<OrgMemberItem[]>([])

const createDialog = ref(false)
const createForm = reactive({
  parent_id: null as string | null,
  org_code: '',
  name: '',
  org_type: 'DEPARTMENT',
  sort_order: 0,
})

const editDialog = ref(false)
const editForm = reactive({
  id: '',
  parent_id: null as string | null,
  name: '',
  org_type: 'DEPARTMENT',
  sort_order: 0,
})

function flatten(nodes: OrgUnitNode[]): OrgUnitNode[] {
  const out: OrgUnitNode[] = []
  for (const n of nodes) {
    out.push(n)
    if (n.children?.length) out.push(...flatten(n.children))
  }
  return out
}

const flatOrgs = computed(() => flatten(treeData.value))

async function loadTree() {
  loadingTree.value = true
  try {
    treeData.value = await getOrgTreeApi(includeArchived.value)
    if (selectedNode.value) {
      const updated = flatOrgs.value.find((n) => n.id === selectedNode.value?.id) || null
      selectedNode.value = updated || treeData.value[0] || null
    } else {
      selectedNode.value = treeData.value[0] || null
    }
    if (selectedNode.value) await loadMembers()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载组织架构失败'))
  } finally {
    loadingTree.value = false
  }
}

async function loadMembers() {
  if (!selectedNode.value) return
  loadingMembers.value = true
  try {
    members.value = await listOrgMembersApi(selectedNode.value.id, includeChildrenMembers.value)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载组织成员失败'))
  } finally {
    loadingMembers.value = false
  }
}

function handleSelectNode(node: OrgUnitNode) {
  selectedNode.value = node
  loadMembers()
}

function openCreateDialog(parent: OrgUnitNode | null) {
  createForm.parent_id = parent?.id || null
  createForm.org_code = ''
  createForm.name = ''
  createForm.org_type = 'DEPARTMENT'
  createForm.sort_order = 0
  createDialog.value = true
}

async function submitCreate() {
  if (!createForm.org_code || !createForm.name) {
    ElMessage.warning('请填写组织编码和组织名称')
    return
  }
  saving.value = true
  try {
    await createOrgApi({ ...createForm })
    ElMessage.success('组织节点创建成功并已写入审计日志')
    createDialog.value = false
    await loadTree()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建组织失败'))
  } finally {
    saving.value = false
  }
}

function openEditDialog(node: OrgUnitNode) {
  editForm.id = node.id
  editForm.parent_id = node.parent_id || null
  editForm.name = node.name
  editForm.org_type = node.org_type
  editForm.sort_order = node.sort_order
  editDialog.value = true
}

async function submitEdit() {
  saving.value = true
  try {
    await updateOrgApi(editForm.id, {
      parent_id: editForm.parent_id,
      move_to_root: editForm.parent_id === null,
      name: editForm.name,
      org_type: editForm.org_type,
      sort_order: editForm.sort_order,
    })
    ElMessage.success('组织节点已更新，子树路径已自动级联刷新')
    editDialog.value = false
    await loadTree()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '更新组织失败'))
  } finally {
    saving.value = false
  }
}

async function handleArchive(node: OrgUnitNode) {
  try {
    await ElMessageBox.confirm(`确认归档空组织「${node.name}」？若存在活跃下级或成员将被后端安全拦截。`, '归档确认', {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await archiveOrgApi(node.id)
    ElMessage.success('组织节点已归档')
    await loadTree()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '归档失败'))
  }
}

onMounted(loadTree)
</script>

<style scoped>
.tree-node {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-right: 8px;
  font-size: 13px;
}

.tree-code {
  font-size: 11px;
  color: #94a3b8;
  font-family: ui-monospace, monospace;
}

.detail-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}
</style>
