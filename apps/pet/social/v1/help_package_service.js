"use strict";

const crypto = require("node:crypto");
const { HELP_PACKAGE_SCHEMA, validateHelpPackage } = require("../contracts/help_package");
const { CATALOG_VERSION } = require("../contracts/catalog");
const { signObject, verifyObject } = require("./object_sign");

function createHelpPackage({
  packageId,
  packageType,
  catalogVersion = CATALOG_VERSION,
  payload = {},
  fromPet,
  toPet,
  privateKey,
} = {}) {
  const draft = {
    kind: HELP_PACKAGE_SCHEMA,
    package_id: packageId || crypto.randomUUID(),
    package_type: packageType,
    catalog_version: catalogVersion,
    payload,
    from_pet: fromPet,
    to_pet: toPet,
  };
  return validateHelpPackage(signObject(draft, privateKey));
}

function verifyHelpPackage(pkg, publicKey) {
  validateHelpPackage(pkg);
  verifyObject(pkg, publicKey);
  return true;
}

module.exports = {
  createHelpPackage,
  verifyHelpPackage,
};