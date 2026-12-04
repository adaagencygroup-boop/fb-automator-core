"use client";
import { toast } from "@/lib/toast";
export { toast };
export function useToast() {
  return toast;
}
export function ToastProvider({ children }) {
  return children;
}
export default toast;