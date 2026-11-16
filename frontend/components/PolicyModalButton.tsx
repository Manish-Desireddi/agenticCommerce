'use client';

import React, { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { ShieldCheck, X, FileText, CheckCircle2, AlertCircle } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { authFetch } from '@/utils/apiConfig';

export const PolicyModalButton = ({ product }: { product: any }) => {
  const [isOpen, setIsOpen] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [policies, setPolicies] = useState<any[]>([]);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (isOpen) {
      document.body.style.overflow = 'hidden';
      document.documentElement.style.overflow = 'hidden';
    } else {
      document.body.style.overflow = '';
      document.documentElement.style.overflow = '';
    }
    return () => {
      document.body.style.overflow = '';
      document.documentElement.style.overflow = '';
    };
  }, [isOpen]);

  const handleClose = () => {
    setIsOpen(false);
  };

  const fetchPolicies = async () => {
    setIsOpen(true);
    setIsLoading(true);
    try {
      const categoryParam = encodeURIComponent(product?.category || 'general');
      const res = await authFetch(`/commerce/resolution/policies?query=Return policy for ${categoryParam}`);
      if (res.ok) {
        const data = await res.json();
        setPolicies(data.policies || data.matches || data.data || []);
      }
    } catch (e) {
      console.error('Failed to fetch policies', e);
    } finally {
      setIsLoading(false);
    }
  };

  const modalContent = (
    <AnimatePresence>
      {isOpen && (
        <div 
          className="fixed inset-0 z-[200] flex items-center justify-center p-4 overflow-y-auto bg-black"
          onClick={handleClose}
          role="dialog"
          aria-modal="true"
        >
          <motion.div 
            initial={{ opacity: 0, scale: 0.95, y: 10 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.95, y: 10 }}
            onClick={(e) => e.stopPropagation()}
            className="bg-[#141414] border border-[#27272A] rounded-xl w-full max-w-lg overflow-hidden flex flex-col max-h-[85vh]"
          >
            <div className="p-4 border-b border-[#27272A] flex items-center justify-between bg-[#1E1E1E]">
              <div className="flex items-center gap-2.5">
                <div className="w-8 h-8 rounded bg-[#059669] border border-emerald-800 text-emerald-400 flex items-center justify-center">
                  <ShieldCheck className="w-4 h-4" />
                </div>
                <div>
                  <h3 className="font-bold text-[#FAFAFA] font-sans text-sm">Return & Refund Policy</h3>
                  <p className="text-[10px] text-[#71717A] font-mono">Hybrid Vector Search Matches</p>
                </div>
              </div>
              <button 
                onClick={handleClose} 
                className="p-1 text-[#71717A] hover:text-[#FAFAFA] rounded hover:bg-[#141414] transition-colors cursor-pointer"
                aria-label="Close policy modal"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 overflow-y-auto space-y-4">
              {isLoading ? (
                <div className="flex flex-col items-center justify-center py-12 space-y-3">
                  <div className="w-8 h-8 border-2 border-[#0052FF] border-t-transparent rounded-full animate-spin"></div>
                  <p className="text-xs text-[#71717A] font-mono">Querying vector embeddings...</p>
                </div>
              ) : policies.length === 0 ? (
                <div className="text-center py-8 text-[#71717A] text-sm">
                  No specific policy found for this category. Standard 14-day return applies.
                </div>
              ) : (
                policies.map((pol, idx) => (
                  <div key={idx} className="border border-[#27272A] rounded-lg p-4 bg-[#1E1E1E]">
                    <div className="flex items-start gap-3">
                      <FileText className="w-4 h-4 text-emerald-400 mt-0.5 shrink-0" />
                      <div>
                        <p className="text-sm text-[#A1A1AA] leading-relaxed">
                          {pol.text || pol.rule_text || pol.title || pol.content}
                        </p>
                        <div className="mt-2 flex items-center gap-3 text-[10px] font-mono text-[#71717A]">
                          <span className="flex items-center gap-1">
                            <CheckCircle2 className="w-3 h-3 text-emerald-400" /> Source: {pol.metadata?.source || pol.source || 'Platform SLA'}
                          </span>
                          <span className="flex items-center gap-1">
                            <AlertCircle className="w-3 h-3 text-[#71717A]" /> Confidence: {pol.score ? `${(pol.score * 100).toFixed(1)}%` : ((1 - (pol.distance || 0)) * 100).toFixed(1) + '%'}
                          </span>
                        </div>
                      </div>
                    </div>
                  </div>
                ))
              )}
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );

  return (
    <>
      <button
        onClick={fetchPolicies}
        className="w-full flex items-center justify-center gap-2 px-4 py-2 bg-[#1E1E1E] border border-[#27272A] text-[#FAFAFA] rounded-lg text-sm font-semibold hover:bg-[#262626] hover:border-[#0052FF] transition-colors cursor-pointer"
      >
        <ShieldCheck className="w-4 h-4 text-emerald-400" />
        View Post-Purchase Policy
      </button>

      {mounted && typeof document !== 'undefined' ? createPortal(modalContent, document.body) : null}
    </>
  );
};
