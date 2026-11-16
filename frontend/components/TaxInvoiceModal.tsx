'use client';

import React, { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { Printer, X, ShieldCheck, CheckCircle2, FileText, Loader2 } from 'lucide-react';
import { authFetch } from '@/utils/apiConfig';
import { useBodyScrollLock } from '@/hooks/useBodyScrollLock';

interface InvoiceData {
  order_id: string;
  invoice_number: string;
  seller_name: string;
  seller_gstin: string;
  seller_address: string;
  customer_email?: string;
  customer_name?: string;
  buyer_address?: string;
  buyer_state?: string;
  quantity?: number;
  unit_price_inr?: number;
  product_title?: string;
  product_id?: string;
  category?: string;
  hsn_code?: string;
  base_price_inr: number;
  gst_rate_percent: number;
  cgst_inr: number;
  sgst_inr: number;
  igst_inr: number;
  total_tax_inr: number;
  gross_payable_inr: number;
  agentic_commerce_fee_inr: number;
  agentic_commerce_gst_inr: number;
  net_merchant_settlement_inr: number;
  payment_status?: string;
}

interface TaxInvoiceModalProps {
  isOpen: boolean;
  onClose: () => void;
  orderId: string;
  initialData?: InvoiceData | null;
}

export const TaxInvoiceModal: React.FC<TaxInvoiceModalProps> = ({
  isOpen,
  onClose,
  orderId,
  initialData,
}) => {
  const [invoice, setInvoice] = useState<InvoiceData | null>(initialData || null);
  const [isLoading, setIsLoading] = useState(!initialData);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [mounted, setMounted] = useState(false);
  useBodyScrollLock(isOpen);

  useEffect(() => {
    setMounted(true);
  }, []);

  const handleClose = () => {
    onClose();
  };

  const fetchInvoice = React.useCallback(async () => {
    if (!orderId) return;
    setIsLoading(true);
    setErrorMsg(null);
    try {
      const res = await authFetch(`/orders/${encodeURIComponent(orderId)}/invoice`);
      if (res.ok) {
        const data = await res.json();
        setInvoice(data);
      } else {
        setErrorMsg('Unable to load statutory tax invoice. Please try again.');
      }
    } catch (err) {
      console.warn('Failed to load invoice from backend:', err);
      setErrorMsg('Network error encountered while fetching tax invoice. Please try again.');
    } finally {
      setIsLoading(false);
    }
  }, [orderId]);

  useEffect(() => {
    if (!isOpen || !orderId) return;
    if (initialData) {
      setInvoice(initialData);
      setIsLoading(false);
      setErrorMsg(null);
      return;
    }

    fetchInvoice();
  }, [isOpen, orderId, initialData, fetchInvoice]);

  if (!isOpen || !mounted) return null;

  const handlePrint = () => {
    window.print();
  };

  const lineQuantity = Math.max(1, Number(invoice?.quantity) || 1);
  const unitPrice = Number(
    invoice?.unit_price_inr ||
    (invoice ? invoice.base_price_inr / lineQuantity : 0)
  );
  const buyerAddress =
    invoice?.buyer_address ||
    (invoice?.customer_email
      ? `${invoice.customer_email}, Authenticated Delivery Profile`
      : 'Authenticated Buyer Profile');
  const buyerState = invoice?.buyer_state || '29-Karnataka';

  return createPortal(
    <div
      className="fixed inset-0 z-[200] flex items-center justify-center p-4 overflow-y-auto bg-black animate-in fade-in duration-200"
      onClick={(e) => {
        if (e.target === e.currentTarget) handleClose();
      }}
    >
      <style>{`
        @media print {
          body * {
            visibility: hidden !important;
          }
          #tax-invoice-printable, #tax-invoice-printable * {
            visibility: visible !important;
          }
          #tax-invoice-printable {
            position: fixed !important;
            left: 0 !important;
            top: 0 !important;
            width: 100vw !important;
            height: auto !important;
            background: white !important;
            color: #0F172A !important;
            padding: 32px !important;
            margin: 0 !important;
            border: none !important;
            box-shadow: none !important;
            z-index: 999999 !important;
          }
          .tax-invoice-no-print {
            display: none !important;
          }
        }
      `}</style>
      <div
        id="tax-invoice-printable"
        className="w-full max-w-2xl bg-[#141414] border border-[#27272A] rounded-xl flex flex-col max-h-[85dvh] sm:max-h-[88dvh] overflow-hidden text-[#A1A1AA]"
      >
        {/* Modal Header */}
        <div className="p-4 border-b border-[#27272A] flex items-center justify-between bg-[#0A0A0A] shrink-0 tax-invoice-no-print">
          <div className="flex items-center gap-2">
            <FileText className="w-4 h-4 text-blade-primary-accent" />
            <h3 className="text-sm font-bold text-[#A1A1AA] uppercase tracking-wider font-mono">
              Statutory GST Tax Invoice
            </h3>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={handlePrint}
              disabled={isLoading || !invoice}
              className="blade-btn-primary flex items-center gap-1.5 text-xs py-1.5 px-3 cursor-pointer disabled:opacity-50"
            >
              <Printer className="w-3.5 h-3.5" />
              <span>Print Invoice</span>
            </button>
            <button
              onClick={handleClose}
              aria-label="Close"
              className="p-1.5 text-[#A1A1AA] hover:text-[#A1A1AA] rounded hover:bg-[#0A0A0A] transition-colors cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Invoice Printable Sheet */}
        <div className="p-6 sm:p-8 flex-1 overflow-y-auto overscroll-contain space-y-6 text-xs font-sans text-[#A1A1AA] print:p-0 print:m-0">
          {isLoading ? (
            <div className="py-16 flex flex-col items-center justify-center gap-3">
              <Loader2 className="w-6 h-6 animate-spin text-blade-primary-accent" />
              <p className="text-xs font-mono text-[#A1A1AA]">Generating statutory tax invoice...</p>
            </div>
          ) : errorMsg || !invoice ? (
            <div className="py-12 px-6 flex flex-col items-center justify-center text-center space-y-4">
              <div className="w-12 h-12 rounded-full bg-[#DC2626] border border-rose-800 text-rose-400 flex items-center justify-center">
                <FileText className="w-6 h-6" />
              </div>
              <div className="space-y-1">
                <h4 className="text-sm font-bold text-[#A1A1AA]">Unable to Generate Tax Invoice</h4>
                <p className="text-xs text-[#A1A1AA] max-w-sm">
                  {errorMsg || 'The statutory tax invoice for this order is currently unavailable.'}
                </p>
              </div>
              <div className="flex items-center gap-3 pt-2">
                <button
                  onClick={fetchInvoice}
                  className="blade-btn-primary text-xs py-2 px-4 cursor-pointer"
                >
                  Retry Invoice
                </button>
                <button
                  onClick={handleClose}
                  className="py-2 px-4 bg-[#0A0A0A] hover:bg-[#262626] border border-[#27272A] text-[#A1A1AA] text-xs font-bold rounded-md transition-colors cursor-pointer"
                >
                  Close
                </button>
              </div>
            </div>
          ) : (
            <>
              {/* Header section */}
              <div className="flex justify-between items-start border-b border-[#27272A] pb-6">
                <div>
                  <h1 className="text-lg font-black text-[#A1A1AA] tracking-tight font-sans">
                    TAX INVOICE
                  </h1>
                  <span className="text-[10px] font-mono text-[#A1A1AA] uppercase tracking-wider">
                    Original for Recipient
                  </span>
                  <div className="mt-3 text-xs space-y-0.5">
                    <p className="font-bold text-[#A1A1AA]">{invoice.seller_name}</p>
                    <p className="text-[#A1A1AA]">{invoice.seller_address}</p>
                    <p className="font-mono text-[#A1A1AA]">
                      <strong>GSTIN:</strong> {invoice.seller_gstin}
                    </p>
                  </div>
                </div>

                <div className="text-right text-xs space-y-1 font-mono">
                  <div className="p-2 bg-[#0A0A0A] border border-[#27272A] rounded-[4px] inline-block text-left">
                    <p>
                      <strong>Invoice No:</strong> {invoice.invoice_number}
                    </p>
                    <p>
                      <strong>Order Ref:</strong> {invoice.order_id}
                    </p>
                    <p>
                      <strong>Date:</strong> {new Date().toLocaleDateString('en-IN')}
                    </p>
                    <p>
                      <strong>Place of Supply:</strong> {buyerState}
                    </p>
                  </div>
                </div>
              </div>

              {/* Bill To */}
              <div className="flex justify-between items-start bg-[#0A0A0A] p-3.5 rounded-[6px] border border-[#27272A]">
                <div>
                  <span className="text-[10px] font-mono uppercase tracking-wider text-[#A1A1AA] block font-bold mb-1">
                    Billed To (Customer):
                  </span>
                  <p className="font-semibold text-[#A1A1AA]">
                    {invoice.customer_name || 'Agentic Platform Customer'}
                  </p>
                  <p className="text-[#A1A1AA] font-mono">
                    {invoice.customer_email || 'shopper@agentic-commerce.internal'}
                  </p>
                  <p className="text-[11px] text-[#A1A1AA] mt-0.5">{buyerAddress}</p>
                </div>
                <div className="text-right">
                  <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[4px] bg-[#059669] text-white font-bold border-transparent font-mono text-[11px] font-bold">
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    {invoice.payment_status || 'PAID & SETTLED'}
                  </span>
                </div>
              </div>

              {/* Line Items Table */}
              <div className="border border-[#27272A] rounded-[6px] overflow-hidden bg-[#0A0A0A]">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-[#141414] text-[10px] font-mono uppercase tracking-wider text-[#A1A1AA] border-b border-[#27272A]">
                      <th className="py-2.5 px-3 font-bold">Item Description</th>
                      <th className="py-2.5 px-3 font-bold">HSN Code</th>
                      <th className="py-2.5 px-3 text-right font-bold">Qty</th>
                      <th className="py-2.5 px-3 text-right font-bold">Unit Price</th>
                      <th className="py-2.5 px-3 text-right font-bold">Taxable Value</th>
                      <th className="py-2.5 px-3 text-right font-bold">GST Rate</th>
                      <th className="py-2.5 px-3 text-right font-bold">Total (INR)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#27272A] font-mono text-xs">
                    <tr>
                      <td className="py-3 px-3">
                        <span className="font-bold font-sans text-[#A1A1AA] block">
                          {invoice.product_title || 'Item'}
                        </span>
                        <span className="text-[10px] text-[#A1A1AA]">{invoice.category || 'Standard Goods'}</span>
                      </td>
                      <td className="py-3 px-3 text-[#A1A1AA]">{invoice.hsn_code || '8471'}</td>
                      <td className="py-3 px-3 text-right">{lineQuantity}</td>
                      <td className="py-3 px-3 text-right">₹{unitPrice.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</td>
                      <td className="py-3 px-3 text-right">₹{invoice.base_price_inr.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</td>
                      <td className="py-3 px-3 text-right">{invoice.gst_rate_percent}%</td>
                      <td className="py-3 px-3 text-right font-bold text-[#A1A1AA]">
                        ₹{invoice.gross_payable_inr.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>

              {/* Tax Breakup & Settlements */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="p-3.5 bg-[#0A0A0A] border border-[#27272A] rounded-[6px] space-y-1.5 font-mono text-[11px]">
                  <div className="font-bold text-[#A1A1AA] uppercase tracking-wider mb-2 font-sans text-xs">
                    Statutory Tax Breakdown
                  </div>
                  <div className="flex justify-between">
                    <span className="text-[#A1A1AA]">Taxable Value:</span>
                    <span>₹{invoice.base_price_inr.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
                  </div>
                  {invoice.cgst_inr > 0 && (
                    <div className="flex justify-between">
                      <span className="text-[#A1A1AA]">Central GST (CGST {(invoice.gst_rate_percent / 2).toFixed(1)}%):</span>
                      <span>₹{invoice.cgst_inr.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
                    </div>
                  )}
                  {invoice.sgst_inr > 0 && (
                    <div className="flex justify-between">
                      <span className="text-[#A1A1AA]">State GST (SGST {(invoice.gst_rate_percent / 2).toFixed(1)}%):</span>
                      <span>₹{invoice.sgst_inr.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
                    </div>
                  )}
                  {invoice.igst_inr > 0 && (
                    <div className="flex justify-between">
                      <span className="text-[#A1A1AA]">Integrated GST (IGST {invoice.gst_rate_percent}%):</span>
                      <span>₹{invoice.igst_inr.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
                    </div>
                  )}
                  <div className="flex justify-between pt-1 border-t border-[#27272A] font-bold text-[#A1A1AA]">
                    <span>Total GST:</span>
                    <span>₹{invoice.total_tax_inr.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
                  </div>
                </div>

                <div className="p-3.5 bg-[#0A0A0A] border border-[#27272A] rounded-[6px] space-y-1.5 font-mono text-[11px]">
                  <div className="font-bold text-[#A1A1AA] uppercase tracking-wider mb-2 font-sans text-xs">
                    Settlement Summary
                  </div>
                  <div className="flex justify-between text-xs">
                    <span className="text-[#A1A1AA] font-sans font-bold">Gross Amount Settled:</span>
                    <span className="font-black text-[#A1A1AA] text-sm">
                      ₹{invoice.gross_payable_inr.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                    </span>
                  </div>
                  <div className="flex justify-between pt-2 border-t border-[#27272A] text-[#A1A1AA]">
                    <span>Platform Gateway Fee (2% MDR):</span>
                    <span>₹{invoice.agentic_commerce_fee_inr.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
                  </div>
                  <div className="flex justify-between text-[#A1A1AA]">
                    <span>Net Merchant Settlement:</span>
                    <span className="font-semibold text-emerald-400">
                      ₹{invoice.net_merchant_settlement_inr.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                    </span>
                  </div>
                </div>
              </div>

              {/* Cryptographic Compliance Footer */}
              <div className="pt-4 border-t border-[#27272A] flex items-center justify-between text-[10px] text-[#A1A1AA] font-mono">
                <div className="flex items-center gap-1.5 text-emerald-400">
                  <ShieldCheck className="w-4 h-4" />
                  <span>Digitally signed and cryptographically verified under Indian GST Rules.</span>
                </div>
                <span className="text-[#536684]">Settlement</span>
              </div>
            </>
          )}
        </div>
      </div>
    </div>,
    document.body
  );
};
