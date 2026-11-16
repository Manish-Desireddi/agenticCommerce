'use client';

import React, { useState } from 'react';
import { CheckCircle2, Copy, Check, ShieldCheck, Printer, X } from 'lucide-react';
import { useConfig } from '@/context/ConfigContext';
import { TaxInvoiceModal } from '@/components/TaxInvoiceModal';

export function generateUUID(): string {
  if (typeof crypto !== 'undefined') {
    if (typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID();
    }
    if (typeof crypto.getRandomValues === 'function') {
      const bytes = new Uint8Array(16);
      crypto.getRandomValues(bytes);
      bytes[6] = (bytes[6] & 0x0f) | 0x40;
      bytes[8] = (bytes[8] & 0x3f) | 0x80;
      const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
      return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
    }
  }
  return 'uuid_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 11);
}

export const SuccessModal: React.FC = () => {
  const { successModal, closeSuccessModal } = useConfig();
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [isInvoiceOpen, setIsInvoiceOpen] = useState(false);

  if (!successModal.isOpen || !successModal.data) return null;

  const { product, orderId, paymentId, auditId, amountInr, timestamp } = successModal.data;

  const copyToClipboard = async (text: string, type: string) => {
    let copied = false;
    if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      try {
        await navigator.clipboard.writeText(text);
        copied = true;
      } catch {
        // Fall back to execCommand below
      }
    }
    if (!copied && typeof document !== 'undefined') {
      try {
        const textArea = document.createElement('textarea');
        textArea.value = text;
        textArea.style.position = 'fixed';
        textArea.style.left = '-999999px';
        textArea.style.top = '-999999px';
        document.body.appendChild(textArea);
        textArea.focus();
        textArea.select();
        copied = document.execCommand('copy');
        document.body.removeChild(textArea);
      } catch {
        copied = false;
      }
    }
    if (copied) {
      setCopiedId(type);
      setTimeout(() => setCopiedId(null), 2000);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black animate-in fade-in duration-200"
      style={{
        WebkitBackdropFilter: 'blur(8px)',
        backdropFilter: 'blur(8px)',
      }}
    >
      <div className="w-full max-w-lg rounded-[6px] bg-[#141414] border border-[#27272A] p-6 sm:p-7 flex flex-col gap-6 relative animate-slide-down">
        {/* Close Button */}
        <button
          onClick={closeSuccessModal}
          className="absolute top-4 right-4 p-1.5 rounded-[4px] text-blade-text-muted hover:text-blade-text-primary hover:bg-[#1E1E1E] transition-colors cursor-pointer"
          aria-label="Close confirmation dialog"
        >
          <X className="w-4 h-4" />
        </button>

        {/* Success Header with Animated Badge */}
        <div className="flex flex-col items-center text-center">
          <div className="w-14 h-14 rounded-full bg-[#1E1E1E] border-2 border-[#059669] flex items-center justify-center text-[#059669] mb-3">
            <CheckCircle2 className="w-8 h-8" />
          </div>
          <h3 className="text-lg font-bold text-blade-text-primary tracking-tight font-sans">
            Order Confirmed & Settled
          </h3>
          <p className="text-xs text-blade-text-muted mt-1 font-sans">
            Payment verified and order successfully confirmed.
          </p>
        </div>

        {/* Amount Hero Box */}
        <div className="p-4 rounded-[5px] bg-[#1E1E1E] border border-[#27272A] flex items-center justify-between">
          <div>
            <span className="text-[10px] font-bold text-blade-text-muted uppercase tracking-wider font-mono">
              Total Amount
            </span>
            <div className="text-2xl font-black text-blade-primary-accent tracking-tight font-mono tabular-nums">
              ₹{amountInr ? Number(amountInr).toLocaleString('en-IN') : '0'}
            </div>
          </div>
          <span className="flex items-center gap-1.5 text-xs font-bold text-white px-3 py-1 rounded-[4px] bg-[#059669] border border-transparent font-mono">
            <ShieldCheck className="w-4 h-4" /> Payment Verified
          </span>
        </div>

        {/* Transaction Telemetry Key-Values */}
        <div className="space-y-2 text-xs font-mono">
          {product && (
            <div className="flex items-center justify-between py-1.5 border-b border-[#27272A]">
              <span className="text-blade-text-muted">Item:</span>
              <span className="font-bold text-blade-text-primary text-right max-w-xs truncate">
                {typeof product === 'string' ? product : product.title}
              </span>
            </div>
          )}

          {paymentId && (
            <div className="flex items-center justify-between py-1.5 border-b border-[#27272A]">
              <span className="text-blade-text-muted">Payment Ref:</span>
              <div className="flex items-center gap-2">
                <span className="text-blade-text-primary font-semibold">{paymentId}</span>
                <button
                  onClick={() => copyToClipboard(paymentId, 'payment')}
                  className="text-blade-text-subtle hover:text-blade-primary-accent transition-colors cursor-pointer"
                  title="Copy payment ID"
                >
                  {copiedId === 'payment' ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                </button>
              </div>
            </div>
          )}

          {orderId && (
            <div className="flex items-center justify-between py-1.5 border-b border-[#27272A]">
              <span className="text-blade-text-muted">Order Reference:</span>
              <div className="flex items-center gap-2">
                <span className="text-blade-text-primary font-semibold">{orderId}</span>
                <button
                  onClick={() => copyToClipboard(orderId, 'order')}
                  className="text-blade-text-subtle hover:text-blade-primary-accent transition-colors cursor-pointer"
                  title="Copy order ID"
                >
                  {copiedId === 'order' ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                </button>
              </div>
            </div>
          )}

          {auditId && (
            <div className="flex items-center justify-between py-1.5 border-b border-[#27272A]">
              <span className="text-blade-text-muted">Receipt Ref:</span>
              <div className="flex items-center gap-2">
                <span className="text-blade-primary-accent font-semibold">{auditId}</span>
                <button
                  onClick={() => copyToClipboard(auditId, 'audit')}
                  className="text-blade-text-subtle hover:text-blade-primary-accent transition-colors cursor-pointer"
                  title="Copy receipt ID"
                >
                  {copiedId === 'audit' ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
                </button>
              </div>
            </div>
          )}

          <div className="flex items-center justify-between py-1.5 text-blade-text-muted">
            <span>Date & Time:</span>
            <span>
              {timestamp ? new Date(timestamp).toLocaleString('en-IN') : new Date().toLocaleString('en-IN')}
            </span>
          </div>
        </div>

        {/* Action Buttons */}
        <div className="flex items-center justify-end gap-3 pt-2 border-t border-blade-canvas-border">
          <button
            onClick={() => setIsInvoiceOpen(true)}
            className="blade-btn-secondary flex items-center gap-1.5 text-xs py-2 px-3 cursor-pointer"
          >
            <Printer className="w-3.5 h-3.5" />
            <span>Print Invoice</span>
          </button>
          <button
            onClick={closeSuccessModal}
            className="blade-btn-primary text-xs py-2 px-5 font-mono cursor-pointer"
          >
            Done
          </button>
        </div>
      </div>

      {isInvoiceOpen && (
        <TaxInvoiceModal
          isOpen={isInvoiceOpen}
          onClose={() => setIsInvoiceOpen(false)}
          orderId={orderId || 'ord_live_default'}
        />
      )}
    </div>
  );
};
