"use client";

import React, { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, Loader2, X } from "lucide-react";

import { convertLead } from "../api/leadApi";
import { Lead, LeadConvertPayload, LeadConvertResponse } from "../types/lead.types";
import { getPipelines, getPipelineStages } from "@/modules/pipelines/api/pipelineApi";
import { getErrorMessage } from "@/lib/api/errors";

interface ConvertLeadModalProps {
  lead: Lead;
  isOpen: boolean;
  onClose: () => void;
  onSuccess?: (result: LeadConvertResponse) => void;
}

export default function ConvertLeadModal({
  lead,
  isOpen,
  onClose,
  onSuccess,
}: ConvertLeadModalProps) {
  const queryClient = useQueryClient();

  const [companyName, setCompanyName] = useState(lead.company || "");
  const [createCompanyIfMissing, setCreateCompanyIfMissing] = useState(true);
  const [createNewContactIfExists, setCreateNewContactIfExists] = useState(false);
  const [includeDeal, setIncludeDeal] = useState(false);
  const [dealTitle, setDealTitle] = useState(`Deal - ${lead.first_name}`);
  const [dealAmount, setDealAmount] = useState("0.00");
  const [pipelineId, setPipelineId] = useState<number | "">("");
  const [stageId, setStageId] = useState<number | "">("");
  const [errorMessage, setErrorMessage] = useState("");

  useEffect(() => {
    if (isOpen) {
      setCompanyName(lead.company || "");
      setDealTitle(`Deal - ${[lead.first_name, lead.last_name].filter(Boolean).join(" ")}`);
      setErrorMessage("");
    }
  }, [isOpen, lead]);

  const { data: pipelineData } = useQuery({
    queryKey: ["pipelines"],
    queryFn: getPipelines,
    enabled: isOpen && includeDeal,
  });
  const pipelines = pipelineData?.items ?? [];

  useEffect(() => {
    if (includeDeal && pipelines.length > 0 && pipelineId === "") {
      const def = pipelines.find((p) => p.is_default) || pipelines[0];
      setPipelineId(def.id);
    }
  }, [includeDeal, pipelines, pipelineId]);

  const { data: stages = [] } = useQuery({
    queryKey: ["pipeline-stages", pipelineId],
    queryFn: () => getPipelineStages(Number(pipelineId)),
    enabled: isOpen && includeDeal && pipelineId !== "",
  });

  useEffect(() => {
    if (includeDeal && stages.length > 0) {
      setStageId(stages[0].id);
    } else if (!includeDeal) {
      setStageId("");
    }
  }, [includeDeal, stages]);

  const mutation = useMutation({
    mutationFn: (payload: LeadConvertPayload) => convertLead(lead.id, payload),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["lead", lead.id] });
      queryClient.invalidateQueries({ queryKey: ["leads"] });
      queryClient.invalidateQueries({ queryKey: ["contacts"] });
      queryClient.invalidateQueries({ queryKey: ["companies"] });
      queryClient.invalidateQueries({ queryKey: ["deals"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      onSuccess?.(result);
      onClose();
    },
    onError: (err) => {
      setErrorMessage(getErrorMessage(err, "Failed to convert lead."));
    },
  });

  if (!isOpen) return null;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage("");

    if (includeDeal && (!pipelineId || !stageId)) {
      setErrorMessage("Please select both a pipeline and a stage for the new deal.");
      return;
    }

    const payload: LeadConvertPayload = {
      company_name: companyName.trim() || undefined,
      create_company_if_missing: createCompanyIfMissing,
      create_new_contact_if_exists: createNewContactIfExists,
    };

    if (includeDeal && pipelineId && stageId) {
      payload.deal_data = {
        title: dealTitle.trim() || undefined,
        amount: dealAmount || "0.00",
        pipeline_id: Number(pipelineId),
        stage_id: Number(stageId),
      };
    }

    mutation.mutate(payload);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div className="w-full max-w-lg rounded-2xl border border-[#273449] bg-[#151D32] p-6 text-[#F5F7FC] shadow-2xl">
        <div className="mb-4 flex items-center justify-between border-b border-[#273449] pb-3">
          <div>
            <h2 className="text-lg font-bold">Convert Lead</h2>
            <p className="text-xs text-[#94A3B8]">
              Create a Contact and optionally link a Company &amp; Deal.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-[#94A3B8] hover:bg-slate-800 hover:text-white"
            aria-label="Close convert modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {errorMessage && (
          <div className="mb-4 flex items-start gap-2.5 rounded-xl border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-200">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
            <span>{errorMessage}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4 text-xs">
          <div>
            <label className="mb-1 block font-semibold uppercase tracking-wider text-[#94A3B8]">
              Company Name (optional)
            </label>
            <input
              type="text"
              value={companyName}
              onChange={(e) => setCompanyName(e.target.value)}
              placeholder="Acme Corp"
              className="w-full rounded-lg border border-[#273449] bg-[#0E1528] px-3 py-2 text-sm text-[#F5F7FC] outline-none focus:border-[#7657F6]"
            />
          </div>

          <label className="flex items-center gap-2 text-[#CBD5E1]">
            <input
              type="checkbox"
              checked={createCompanyIfMissing}
              onChange={(e) => setCreateCompanyIfMissing(e.target.checked)}
              className="rounded border-[#273449] bg-[#0E1528]"
            />
            Create company automatically if it does not exist
          </label>

          <label className="flex items-center gap-2 text-[#CBD5E1]">
            <input
              type="checkbox"
              checked={createNewContactIfExists}
              onChange={(e) => setCreateNewContactIfExists(e.target.checked)}
              className="rounded border-[#273449] bg-[#0E1528]"
            />
            Create a new Contact even if email/phone already matches
          </label>

          <div className="border-t border-[#273449] pt-3">
            <label className="flex items-center gap-2 font-semibold text-[#F5F7FC]">
              <input
                type="checkbox"
                checked={includeDeal}
                onChange={(e) => setIncludeDeal(e.target.checked)}
                className="rounded border-[#273449] bg-[#0E1528]"
              />
              Also create a Deal
            </label>
          </div>

          {includeDeal && (
            <div className="space-y-3 rounded-xl border border-[#273449] bg-[#0E1528] p-3.5">
              <div>
                <label className="mb-1 block font-semibold uppercase tracking-wider text-[#94A3B8]">
                  Deal Title
                </label>
                <input
                  type="text"
                  value={dealTitle}
                  onChange={(e) => setDealTitle(e.target.value)}
                  className="w-full rounded-lg border border-[#273449] bg-[#151D32] px-3 py-2 text-sm text-[#F5F7FC] outline-none focus:border-[#7657F6]"
                />
              </div>

              <div>
                <label className="mb-1 block font-semibold uppercase tracking-wider text-[#94A3B8]">
                  Amount (USD)
                </label>
                <input
                  type="number"
                  step="0.01"
                  value={dealAmount}
                  onChange={(e) => setDealAmount(e.target.value)}
                  className="w-full rounded-lg border border-[#273449] bg-[#151D32] px-3 py-2 text-sm text-[#F5F7FC] outline-none focus:border-[#7657F6]"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-semibold uppercase tracking-wider text-[#94A3B8]">
                    Pipeline
                  </label>
                  <select
                    value={pipelineId}
                    onChange={(e) => setPipelineId(e.target.value ? Number(e.target.value) : "")}
                    className="w-full rounded-lg border border-[#273449] bg-[#151D32] px-2.5 py-2 text-sm text-[#F5F7FC]"
                  >
                    <option value="">Select pipeline</option>
                    {pipelines.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="mb-1 block font-semibold uppercase tracking-wider text-[#94A3B8]">
                    Stage
                  </label>
                  <select
                    value={stageId}
                    onChange={(e) => setStageId(e.target.value ? Number(e.target.value) : "")}
                    className="w-full rounded-lg border border-[#273449] bg-[#151D32] px-2.5 py-2 text-sm text-[#F5F7FC]"
                  >
                    <option value="">Select stage</option>
                    {stages.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            </div>
          )}

          <div className="flex justify-end gap-3 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-[#273449] px-4 py-2 text-xs font-semibold text-[#CBD5E1] hover:bg-slate-800"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={mutation.isPending}
              className="inline-flex items-center gap-2 rounded-lg bg-[#7657F6] px-4 py-2 text-xs font-semibold text-white hover:bg-[#6846ed] disabled:opacity-60"
            >
              {mutation.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <CheckCircle2 className="h-3.5 w-3.5" />
              )}
              Convert Lead
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
