"use client";

import { useMutation } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { FailureNotice } from "@/components/ui/notice";
import { api } from "@/lib/api";

interface PdfDownloadProps {
  path: string;
  company: string;
  variant?: "primary" | "secondary";
}

/** The PDF is made when asked for, so this waits for it and can say what went wrong. */
export function PdfDownload({ path, company, variant = "secondary" }: PdfDownloadProps) {
  const download = useMutation({
    mutationFn: () => api.file(path),
    onSuccess: (file) => {
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = `Proposal for ${company}.pdf`;
      link.click();
      // Some browsers read the file a moment after the click.
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    },
  });
  return (
    <div className="space-y-3">
      <Button variant={variant} disabled={download.isPending} onClick={() => download.mutate()}>
        {download.isPending ? "Making the PDF…" : "Download PDF"}
      </Button>
      {download.error && <FailureNotice title="The PDF didn't download" error={download.error} />}
    </div>
  );
}
