"use strict";

class SocialError extends Error {
  constructor(code, message, status = 400) {
    super(message);
    this.name = "SocialError";
    this.code = code;
    this.status = status;
  }
}

module.exports = { SocialError };