import React from "react";
import { Volume2 } from "lucide-react";

export default function SampleCallAudio() {
  return (
    <section
      id="sample-call"
      aria-labelledby="sample-call-heading"
      className="relative z-10 mx-auto max-w-4xl px-5 py-14 lg:px-8 lg:py-20"
    >
      <div className="rounded-2xl border border-white/10 bg-[#0E1424] p-6 sm:p-8 shadow-xl">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-[#24C8D8]/30 bg-[#24C8D8]/10 text-[#24C8D8]">
            <Volume2 className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <h2
              id="sample-call-heading"
              className="text-2xl font-bold tracking-tight text-white sm:text-3xl"
            >
              Hear LeadVoix in Action
            </h2>
            <p className="mt-1 text-sm text-slate-300">
              Listen to how LeadVoix answers enquiries, captures caller details and helps businesses avoid missed opportunities.
            </p>
          </div>
        </div>

        <div className="mt-6 rounded-xl border border-white/10 bg-[#070A12] p-4 text-xs text-slate-300">
          Illustrative business enquiry audio demonstration is being prepared. Once a verified MP3 file is added at{" "}
          <code className="rounded bg-white/5 px-1.5 py-0.5 font-mono text-[#24C8D8]">/audio/sample-call.mp3</code>,
          the audio player will be enabled here.
        </div>
      </div>
    </section>
  );
}
