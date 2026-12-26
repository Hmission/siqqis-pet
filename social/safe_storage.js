"use strict";

const { SocialError } = require("./errors");

function createSafeStorageBox(safeStorage) {
  const available = () => {
    try {
      return Boolean(safeStorage && safeStorage.isEncryptionAvailable && safeStorage.isEncryptionAvailable());
    } catch {
      return false;
    }
  };
  return {
    encrypt(text) {
      if (!available()) {
        throw new SocialError("secret_box_unavailable", "系统密钥库不可用，无法安全保存社交身份", 500);
      }
      return safeStorage.encryptString(String(text)).toString("base64");
    },
    decrypt(value) {
      if (!available()) {
        throw new SocialError("secret_box_unavailable", "系统密钥库不可用，无法读取社交身份", 500);
      }
      return safeStorage.decryptString(Buffer.from(String(value), "base64"));
    },
  };
}

module.exports = { createSafeStorageBox };