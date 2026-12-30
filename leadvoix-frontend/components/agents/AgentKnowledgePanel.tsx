"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  Edit2,
  Plus,
  Trash2,
} from "lucide-react";

import api from "@/lib/api/axios";
import { getErrorMessage } from "@/lib/api/errors";
import {
  ConfirmationDialog,
  DangerButton,
  FormField,
  PrimaryButton,
  SecondaryButton,
  StatusBadge,
} from "@/components/crm";

export type AgentKnowledgeItem = {
  id: number;
  title: string;
  content: string;
  source_type: string;
  is_active: boolean;
  agent_id: number;
};

type KnowledgeFormState = {
  title: string;
  content: string;
  source_type: string;
  is_active: boolean;
};

const EMPTY_KNOWLEDGE_FORM: KnowledgeFormState = {
  title: "",
  content: "",
  source_type: "manual",
  is_active: true,
};

const SOURCE_TYPE_OPTIONS = [
  { value: "manual", label: "Manual Entry" },
  { value: "faq", label: "FAQ / Objection Handling" },
  { value: "script", label: "Call Script / Playbook" },
  { value: "product", label: "Product / Pricing Info" },
];

interface AgentKnowledgePanelProps {
  agent: { id: number; name: string } | null;
}

export default function AgentKnowledgePanel({ agent }: AgentKnowledgePanelProps) {
  const [items, setItems] = useState<AgentKnowledgeItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  const [form, setForm] = useState<KnowledgeFormState>(EMPTY_KNOWLEDGE_FORM);
  const [editingKnowledgeId, setEditingKnowledgeId] = useState<number | null>(null);
  const [itemToDelete, setItemToDelete] = useState<AgentKnowledgeItem | null>(null);
  const [deleteLoading, setDeleteLoading] = useState(false);

  const resetForm = () => {
    setForm(EMPTY_KNOWLEDGE_FORM);
    setEditingKnowledgeId(null);
  };

  const loadKnowledge = useCallback(async (agentId: number) => {
    try {
      setLoading(true);
      setError("");
      const res = await api.get<AgentKnowledgeItem[]>(`/agents/${agentId}/knowledge`);
      setItems(res.data);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to load agent knowledge items."));
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    resetForm();
    setSuccess("");
    setError("");
    if (agent) {
      loadKnowledge(agent.id);
    } else {
      setItems([]);
    }
  }, [agent, loadKnowledge]);

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!agent) return;

    const cleanTitle = form.title.trim();
    const cleanContent = form.content.trim();

    if (!cleanTitle) {
      setError("Knowledge title is required.");
      return;
    }
    if (!cleanContent) {
      setError("Knowledge content is required.");
      return;
    }

    try {
      setSaving(true);
      setError("");
      setSuccess("");

      const payload = {
        title: cleanTitle,
        content: cleanContent,
        source_type: form.source_type || "manual",
        is_active: form.is_active,
      };

      if (editingKnowledgeId) {
        await api.put(`/agents/${agent.id}/knowledge/${editingKnowledgeId}`, payload);
        setSuccess("Knowledge item updated.");
      } else {
        await api.post(`/agents/${agent.id}/knowledge`, payload);
        setSuccess("Knowledge item added to agent.");
      }

      resetForm();
      await loadKnowledge(agent.id);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to save knowledge item."));
    } finally {
      setSaving(false);
    }
  };

  const handleEdit = (item: AgentKnowledgeItem) => {
    setEditingKnowledgeId(item.id);
    setForm({
      title: item.title,
      content: item.content,
      source_type: item.source_type || "manual",
      is_active: item.is_active,
    });
    setError("");
    setSuccess("");
  };

  const handleConfirmDelete = async () => {
    if (!agent || !itemToDelete) return;
    try {
      setDeleteLoading(true);
      setError("");
      setSuccess("");
      await api.delete(`/agents/${agent.id}/knowledge/${itemToDelete.id}`);
      if (editingKnowledgeId === itemToDelete.id) {
        resetForm();
      }
      setSuccess(`Deleted "${itemToDelete.title}".`);
      setItemToDelete(null);
      await loadKnowledge(agent.id);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to delete knowledge item."));
    } finally {
      setDeleteLoading(false);
    }
  };

  return (
    <section className="rounded-xl border border-[#273449] bg-[#151D32] p-6 shadow-sm">
      <div className="mb-5 flex flex-col gap-2 border-b border-[#273449] pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <BookOpen className="h-4 w-4 text-[#24C8D8]" />
            <h2 className="text-lg font-semibold text-[#F5F7FC]">
              Agent Knowledge Base
            </h2>
          </div>
          <p className="mt-1 text-xs text-[#94A3B8]">
            {agent
              ? `Grounded facts, FAQs, and scripts injected for "${agent.name}" (ID #${agent.id}).`
              : "Select or create an AI Voice Agent to manage its knowledge base."}
          </p>
        </div>

        {editingKnowledgeId && (
          <SecondaryButton size="sm" onClick={resetForm}>
            <Plus className="h-3.5 w-3.5" />
            New Entry
          </SecondaryButton>
        )}
      </div>

      {!agent ? (
        <div className="rounded-lg border border-dashed border-[#273449] bg-[#0E1528] p-6 text-center text-sm text-[#94A3B8]">
          No agent selected. Click &ldquo;Knowledge&rdquo; on any configured agent above to manage its knowledge entries.
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-12">
          {/* Knowledge Form */}
          <form onSubmit={handleSubmit} className="space-y-4 lg:col-span-5">
            {error && (
              <div className="flex items-center gap-2 rounded-lg border border-rose-500/20 bg-rose-500/10 px-3 py-2.5 text-xs text-rose-300">
                <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
                <span>{error}</span>
              </div>
            )}

            {success && (
              <div className="flex items-center gap-2 rounded-lg border border-emerald-500/20 bg-emerald-500/10 px-3 py-2.5 text-xs text-emerald-300">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                <span>{success}</span>
              </div>
            )}

            <FormField
              label="Knowledge Title"
              name="knowledge_title"
              value={form.title}
              onChange={(e) => setForm((prev) => ({ ...prev, title: e.target.value }))}
              placeholder="e.g. Pricing Tiers & Refund Policy"
              required
            />

            <FormField
              label="Category / Source Type"
              name="knowledge_source_type"
              as="select"
              value={form.source_type}
              onChange={(e) => setForm((prev) => ({ ...prev, source_type: e.target.value }))}
              options={SOURCE_TYPE_OPTIONS}
            />

            <FormField
              label="Knowledge Content"
              name="knowledge_content"
              as="textarea"
              rows={5}
              value={form.content}
              onChange={(e) => setForm((prev) => ({ ...prev, content: e.target.value }))}
              placeholder="Enter accurate product details, pricing, hours, or objection responses..."
              required
            />

            <label className="flex cursor-pointer items-center gap-2.5 text-xs font-medium text-[#F5F7FC]">
              <input
                type="checkbox"
                checked={form.is_active}
                onChange={(e) => setForm((prev) => ({ ...prev, is_active: e.target.checked }))}
                className="h-4 w-4 rounded border-[#273449] bg-[#0E1528] text-[#7657F6] focus:ring-[#7657F6]/30 focus:ring-offset-0"
              />
              <span>Active (Include in live call context)</span>
            </label>

            <div className="flex items-center justify-end gap-2 pt-2">
              {editingKnowledgeId && (
                <SecondaryButton type="button" size="sm" onClick={resetForm} disabled={saving}>
                  Cancel
                </SecondaryButton>
              )}
              <PrimaryButton type="submit" size="sm" loading={saving}>
                {editingKnowledgeId ? "Save Knowledge" : "Add Knowledge"}
              </PrimaryButton>
            </div>
          </form>

          {/* Knowledge List */}
          <div className="space-y-3 lg:col-span-7">
            <div className="flex items-center justify-between text-xs text-[#94A3B8]">
              <span className="font-semibold uppercase tracking-wider">
                Entries ({items.length})
              </span>
              <span className="font-mono">Agent #{agent.id}</span>
            </div>

            {loading ? (
              <div className="rounded-lg border border-[#273449] bg-[#0E1528] py-8 text-center text-xs text-[#94A3B8]">
                Loading knowledge base...
              </div>
            ) : items.length === 0 ? (
              <div className="rounded-lg border border-dashed border-[#273449] bg-[#0E1528] p-6 text-center text-xs text-[#94A3B8]">
                No knowledge entries yet for {agent.name}. Add FAQs, pricing, or scripts on the left.
              </div>
            ) : (
              <div className="space-y-3">
                {items.map((item) => (
                  <div
                    key={item.id}
                    className={`rounded-xl border p-4 transition ${
                      editingKnowledgeId === item.id
                        ? "border-[#7657F6] bg-[#7657F6]/5"
                        : "border-[#273449] bg-[#0E1528]"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <h3 className="text-sm font-semibold text-[#F5F7FC]">{item.title}</h3>
                        <span className="mt-0.5 inline-block font-mono text-[11px] uppercase text-[#24C8D8]">
                          {item.source_type}
                        </span>
                      </div>
                      <StatusBadge status={item.is_active ? "active" : "inactive"} />
                    </div>

                    <p className="mt-2 whitespace-pre-wrap text-xs leading-relaxed text-[#94A3B8] line-clamp-4">
                      {item.content}
                    </p>

                    <div className="mt-3 flex items-center justify-end gap-2 border-t border-[#273449]/60 pt-2.5">
                      <SecondaryButton size="sm" onClick={() => handleEdit(item)}>
                        <Edit2 className="h-3.5 w-3.5" />
                        Edit
                      </SecondaryButton>
                      <DangerButton size="sm" onClick={() => setItemToDelete(item)}>
                        <Trash2 className="h-3.5 w-3.5" />
                        Delete
                      </DangerButton>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      <ConfirmationDialog
        isOpen={Boolean(itemToDelete)}
        onClose={() => setItemToDelete(null)}
        onConfirm={handleConfirmDelete}
        title="Delete Knowledge Entry"
        message={`Are you sure you want to delete "${itemToDelete?.title}" from ${agent?.name ?? "this agent"}?`}
        confirmLabel="Delete Entry"
        variant="danger"
        loading={deleteLoading}
      />
    </section>
  );
}
