export function isValidPhoneNumber(phone: string): boolean {
  if (!phone || !phone.trim()) return false;
  const cleaned = phone.trim().replace(/[\s.\-()]/g, "");
  const vnPhoneRegex = /^(0|\+84)[235789]\d{8,9}$/;
  return vnPhoneRegex.test(cleaned);
}
export interface PasswordValidationResult {
  isValid: boolean;
  message?: string;
  hasMinLength: boolean;
  hasUppercase: boolean;
  hasLowercase: boolean;
  hasNumber: boolean;
  hasSpecialChar: boolean;
}
export function validatePassword(password: string): PasswordValidationResult {
  const p = password || "";
  const hasMinLength = p.length >= 8;
  const hasUppercase = /[A-Z]/.test(p);
  const hasLowercase = /[a-z]/.test(p);
  const hasNumber = /[0-9]/.test(p);
  const hasSpecialChar = /[^a-zA-Z0-9]/.test(p);
  const isValid = hasMinLength && hasUppercase && hasLowercase && hasNumber && hasSpecialChar;
  let message = "";
  if (!isValid) {
    const missing: string[] = [];
    if (!hasMinLength) missing.push("tối thiểu 8 ký tự");
    if (!hasUppercase) missing.push("1 chữ hoa (A-Z)");
    if (!hasLowercase) missing.push("1 chữ thường (a-z)");
    if (!hasNumber) missing.push("1 chữ số (0-9)");
    if (!hasSpecialChar) missing.push("1 ký tự đặc biệt (@, #, $, %, *, !...)");
    message = `Mật khẩu yêu cầu: ${missing.join(", ")}.`;
  }
  return {
    isValid,
    message,
    hasMinLength,
    hasUppercase,
    hasLowercase,
    hasNumber,
    hasSpecialChar,
  };
}
export function isValidPassword(password: string): boolean {
  return validatePassword(password).isValid;
}