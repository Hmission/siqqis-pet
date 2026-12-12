"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { SocialError } = require("../errors");
const {
  CATALOG_VERSION,
  CHECKLIST_IDS,
  CHECKLIST_LABELS,
  POSTCARD_ASSET_IDS,
  POSTCARD_ASSET_LABELS,
  COUNTS,
  assertChecklistId,
  assertPostcardAssetId,
} = require("../contracts/catalog");
const { validateHelpPackage } = require("../contracts/help_package");
const { listChecklists, listPostcards, labelOf } = require("../v1/catalog_view");

function checklistPackage(overrides = {}) {
  return {
    kind: "siqqis.help_package.v1",
    package_id: "p1",
    package_type: "checklist",
    catalog_version: 1,
    payload: { checklist_id: "ship_preflight" },
    from_pet: "ed25519:abc",
    to_pet: "ed25519:def",
    sig: "x",
    ...overrides,
  };
}

function postcardPackage(overrides = {}) {
  return {
    kind: "siqqis.help_package.v1",
    package_id: "p1",
    package_type: "postcard",
    catalog_version: 1,
    payload: { asset_id: "postcard_tea" },
    from_pet: "ed25519:abc",
    to_pet: "ed25519:def",
    sig: "x",
    ...overrides,
  };
}

test("正式目录冻结且计数正确", () => {
  assert.deepEqual([...CHECKLIST_IDS], ["ship_preflight", "focus_reset", "review_trip"]);
  assert.deepEqual([...POSTCARD_ASSET_IDS], ["postcard_tea", "postcard_ladder", "postcard_goodnight", "postcard_spark"]);
  assert.ok(Object.isFrozen(CHECKLIST_IDS));
  assert.ok(Object.isFrozen(POSTCARD_ASSET_IDS));
  for (const code of CHECKLIST_IDS) {
    assert.ok(typeof CHECKLIST_LABELS[code] === "string" && CHECKLIST_LABELS[code].trim(), `checklist 标签缺失: ${code}`);
  }
  for (const code of POSTCARD_ASSET_IDS) {
    assert.ok(typeof POSTCARD_ASSET_LABELS[code] === "string" && POSTCARD_ASSET_LABELS[code].trim(), `postcard 标签缺失: ${code}`);
  }
  assert.equal(COUNTS.checklists, 3);
  assert.equal(COUNTS.postcards, 4);
  assert.equal(CATALOG_VERSION, 1);
});

test("assertChecklistId 只放行登记值", () => {
  assert.equal(assertChecklistId("ship_preflight"), "ship_preflight");
  assert.equal(assertChecklistId("focus_reset"), "focus_reset");
  assert.equal(assertChecklistId("review_trip"), "review_trip");
  for (const bad of ["default", "ship_preflight2", ""]) {
    assert.throws(() => assertChecklistId(bad), (err) => {
      assert.ok(err instanceof SocialError);
      assert.equal(err.code, "catalog_invalid_checklist");
      assert.equal(err.status, 400);
      return true;
    });
  }
});

test("assertPostcardAssetId 只放行登记值", () => {
  assert.equal(assertPostcardAssetId("postcard_tea"), "postcard_tea");
  assert.equal(assertPostcardAssetId("postcard_ladder"), "postcard_ladder");
  assert.equal(assertPostcardAssetId("postcard_goodnight"), "postcard_goodnight");
  assert.equal(assertPostcardAssetId("postcard_spark"), "postcard_spark");
  for (const bad of ["default", "postcard_tea2", ""]) {
    assert.throws(() => assertPostcardAssetId(bad), (err) => {
      assert.ok(err instanceof SocialError);
      assert.equal(err.code, "catalog_invalid_postcard");
      assert.equal(err.status, 400);
      return true;
    });
  }
});

test("validateHelpPackage 放行合法 checklist/postcard 帮助包", () => {
  const checklistPkg = checklistPackage();
  assert.equal(validateHelpPackage(checklistPkg), checklistPkg);
  assert.doesNotThrow(() => validateHelpPackage(checklistPackage()));
  assert.doesNotThrow(() => validateHelpPackage(postcardPackage()));
});

test("validateHelpPackage 拒绝未登记 ID（含 default 占位）", () => {
  for (const bad of ["default", "nope"]) {
    assert.throws(
      () => validateHelpPackage(checklistPackage({ payload: { checklist_id: bad } })),
      (err) => {
        assert.ok(err instanceof SocialError);
        assert.equal(err.code, "help_package_payload_unknown_id");
        assert.equal(err.status, 400);
        return true;
      }
    );
    assert.throws(
      () => validateHelpPackage(postcardPackage({ payload: { asset_id: bad } })),
      (err) => {
        assert.ok(err instanceof SocialError);
        assert.equal(err.code, "help_package_payload_unknown_id");
        assert.equal(err.status, 400);
        return true;
      }
    );
  }
});

test("validateHelpPackage 缺键仍报 missing_key", () => {
  assert.throws(
    () => validateHelpPackage(checklistPackage({ payload: {} })),
    (err) => {
      assert.ok(err instanceof SocialError);
      assert.equal(err.code, "help_package_payload_missing_key");
      return true;
    }
  );
  assert.throws(
    () => validateHelpPackage(postcardPackage({ payload: {} })),
    (err) => {
      assert.ok(err instanceof SocialError);
      assert.equal(err.code, "help_package_payload_missing_key");
      return true;
    }
  );
});

test("catalog_view 暴露 checklist/postcard 目录与标签", () => {
  assert.equal(listChecklists().length, 3);
  assert.equal(listPostcards().length, 4);
  assert.equal(labelOf("checklist", "ship_preflight"), "发布前自检");
  assert.equal(labelOf("postcard", "postcard_tea"), "递茶明信片");
});