# Sample outputs: reference vs base vs fine-tuned

Raw generations from `outputs/base_vs_finetuned_results.json`, unedited.

## MM-004: No stock posting possible for this material

<details><summary>Reference (from the sheet)</summary>

```json
{
  "sap_module": "MM",
  "issue_level": "L1",
  "priority": "High",
  "probable_root_causes": [
    "The material master does not have the required plant/storage location views (e.g., MRP 1, Plant Data/Stor. 1) extended",
    "The material type is not configured to allow quantity or value updating in the plant",
    "The stock type or special stock indicator is not supported for the selected movement type",
    "The material is marked for deletion or is subject to a posting block at plant level",
    "The storage location does not exist or is not extended for the material in the plant",
    "Movement type restrictions are active via configuration (OMJJ) preventing posting for this material type or plant combination"
  ],
  "primary_tcode": "MIGO",
  "related_tcodes": [
    "MM03",
    "MM60",
    "MMBE",
    "MB1A",
    "MB1B",
    "MB1C",
    "MB52",
    "OMJJ",
    "SE16N",
    "SU53"
  ],
  "resolution_category": "Material Master Data / Inventory Management",
  "resolution_steps": [
    {
      "title": "Resolution path 1",
      "steps": [
        "Identify the material type using MM03 → Basic Data 1 view",
        "Go to Transaction code OMS2.or use the path :SPRO → SAP REF IMG→Materials Management → Material Master → Basic Settings → Define Attributes of Material Types. Position the material type of that material",
        "Click on Quantity and value updating which is in left side",
        "Postion the valuation area of that material",
        "Check quantity updating and value updating and save",
        "Then run the transaction again"
      ]
    },
    {
      "title": "Extend Material Master to Plant/Storage Location",
      "steps": [
        "Execute transaction MM01 or MM02",
        "Enter the material number",
        "Select the required organizational levels (Plant, Storage Location)",
        "Ensure views such as 'Plant Data / Stor. 1', 'Plant Data / Stor. 2', 'MRP 1', and 'General Plant Data / Storage' are selected",
        "Maintain all mandatory fields (e.g., MRP type, storage conditions, unit of measure)",
        "Save the material master",
        "Retry the goods movement in MIGO"
      ]
    },
    {
      "title": "Check for Material Deletion Flag or Posting Block",
      "steps": [
        "Execute MM03 for the material",
        "Navigate to the Plant Data view",
        "Check if the 'Deletion Flag' or 'Posting Block' indicator is set at the plant or storage location level",
        "If the deletion flag is set incorrectly, use MM02 to remove it (subject to business approval)",
        "If a posting block is active, coordinate with the responsible team to release it",
        "Save the changes and retry the goods movement in MIGO"
      ]
    },
    {
      "title": "Verify Storage Location Extension",
      "steps": [
        "Execute MM03 → Select Storage Location view",
        "Check whether the storage location is extended for the material in the required plant",
        "If not extended, use MM01/MM02 to extend the material to the required storage location",
        "Maintain relevant fields (e.g., storage bin, picking area if WM is active)",
        "Save the material master record",
        "Reattempt the goods movement in MIGO and verify successful posting"
      ]
    },
    {
      "title": "Review Movement Type Configuration (OMJJ)",
      "steps": [
        "Execute OMJJ or navigate via SPRO → Materials Management → Inventory Management → Movement Types → Copy, Change Movement Types",
        "Select the movement type being used (e.g., 101, 201, 261)",
        "Review the allowed transaction/event types and special stock categories for the movement type",
        "Confirm that the material type and plant combination is permitted under this movement type",
        "After correction, retest the goods movement and validate the posting"
      ]
    }
  ],
  "verification_steps": [
    "Open MMBE and verify that stock overview for the material and plant is accessible and reflects correct stock levels",
    "Execute MIGO in display mode and confirm the goods movement document was successfully posted without errors",
    "Check MB52 to verify warehouse stocks are updated for the material and storage location"
  ],
  "escalation_trigger": {
    "escalate_to": null,
    "conditions": [
      "Material master settings need modification",
      "Material type configuration does not support stock postings",
      "Material is blocked centrally or through MDG workflow",
      "Issue persists after validating material master data",
      "Multiple materials are affected, indicating a configuration issue"
    ]
  },
  "resolution_status": "Resolvable at L1"
}
```
</details>

### base (verdict: Incorrect)

```json
{
  "sap_module": "MM",
  "issue_level": "L2",
  "priority": "Medium",
  "probable_root_causes": [
    "Material type not managed on a quantity basis",
    "Stock posting authorization issues"
  ],
  "primary_tcode": "MM",
  "related_tcodes": [
    "MM",
    "MM01",
    "MM02"
  ],
  "resolution_category": "Technical",
  "resolution_steps": [
    {
      "title": "Verify Material Type Management",
      "steps": [
        "Check if the material type is managed on a quantity basis",
        "Update the material type if necessary"
      ]
    },
    {
      "title": "Review Stock Posting Permissions",
      "steps": [
        "Ensure the user has the necessary authorization to post stocks",
        "Grant authorization if required"
      ]
    }
  ],
  "verification_steps": [
    "Review the material type management settings",
    "Check the stock posting permissions"
  ],
  "escalation_trigger": {
    "escalate_to": "Technical Support",
    "conditions": [
      "Material type not managed on a quantity basis",
      "Stock posting authorization issues"
    ]
  },
  "resolution_status": "Resolvable at L2"
}
```

### finetuned (verdict: Incorrect)

```text
{"sap_module": "MM", "issue_level": "L1", "priority": "High", "probable_root_causes": ["The material type is configured with a quantity-based stock management type (e.g., QTY), but the user has updated the quantity without updating the stock value (e.g., through a transaction like MIGO or MIR).", "The material has been deleted or archived, and the stock has been removed from the system, preventing any further stock movements."], "primary_tcode": "MB51", "related_tcodes": ["MB51", "MRBR", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "ME22N", "ME21N", "
```

## MM-005: Deficit of Stock for Material

<details><summary>Reference (from the sheet)</summary>

```json
{
  "sap_module": "MM",
  "issue_level": "L1",
  "priority": "High",
  "probable_root_causes": [
    "The requested issue quantity exceeds the available unrestricted stock at the plant/storage location",
    "Stock exists in a different stock type (e.g., quality inspection, blocked stock) and is not available for goods issue",
    "Stock is reserved for another order (production order, sales order) and the available quantity is already committed",
    "Goods receipt has not yet been posted for the incoming material, causing a stock deficit",
    "Incorrect plant or storage location is selected during goods issue",
    "Negative stock is not allowed for the movement type or plant configuration",
    "Stock was consumed by a previous posting that was not accounted for in planning"
  ],
  "primary_tcode": "MIGO",
  "related_tcodes": [
    "MMBE",
    "MB52",
    "MB51",
    "MB1A",
    "MB1B",
    "MB5B",
    "MD04",
    "ME2M",
    "CO27",
    "VL02N",
    "SU53",
    "SE16N"
  ],
  "resolution_category": "Stock Verification & Goods Receipt / Reservation Review",
  "resolution_steps": [
    {
      "title": "Verify Current Stock Availability",
      "steps": [
        "Execute transaction MMBE (Stock Overview)",
        "Enter the material number and plant",
        "Review the unrestricted stock, quality inspection stock, and blocked stock quantities",
        "Confirm whether sufficient unrestricted stock is available for the goods issue",
        "If stock is in quality inspection or blocked status, coordinate with QM/Warehouse team to release or transfer the stock",
        "Once stock is available, retry the goods issue in MIGO"
      ]
    },
    {
      "title": "Check Open Reservations and Stock Commitments",
      "steps": [
        "Execute MB25 or MD04 for the material and plant",
        "Review all open reservations and planned orders consuming the stock",
        "Identify if the available stock has already been committed to other orders",
        "Coordinate with the planning/production team to reprioritize or cancel unnecessary reservations",
        "If the reservation is not required, use MB22 to delete or reduce the reservation quantity",
        "Retry the goods issue after ensuring sufficient free stock is available"
      ]
    },
    {
      "title": "Post Pending Goods Receipt to Increase Stock",
      "steps": [
        "Verify whether a purchase order or production order is pending goods receipt using ME2M or MB51",
        "Confirm with the warehouse/receiving team if goods have been physically received but not posted in SAP",
        "Execute MIGO → Goods Receipt → Against Purchase Order (movement type 101) or Against Production Order (movement type 101)",
        "Enter the PO/Production Order number and verify the quantities",
        "Post the goods receipt to update the stock balance",
        "Return to the original goods issue and verify that sufficient stock is now available",
        "Post the goods issue successfully"
      ]
    },
    {
      "title": "Correct Plant or Storage Location Selection",
      "steps": [
        "Review the goods issue document in MIGO for the plant and storage location entered",
        "Cross-check with MMBE to confirm which plant/storage location holds the available stock",
        "Cancel the incorrect goods issue attempt if already initiated",
        "Re-enter the goods issue in MIGO with the correct plant and storage location",
        "Verify the stock quantity is sufficient at the corrected location",
        "Post the goods issue and confirm successful stock deduction"
      ]
    },
    {
      "title": "Enable Negative Stock (If Business Approved)",
      "steps": [
        "Confirm with the business/finance team whether negative stock is allowed for this plant",
        "Navigate to SPRO → Materials Management → Inventory Management → Plant Parameters → Allow Negative Stocks",
        "Alternatively, check plant-level settings via OMB2 or OMJJ",
        "If approved, enable negative stock for the plant",
        "Note: Enabling negative stock should be a last resort and must be approved by the inventory/finance controller",
        "After enabling, retry the goods issue and confirm the posting is successful",
        "Ensure corrective actions are planned to replenish stock and avoid recurring deficits"
      ]
    }
  ],
  "verification_steps": [
    "Execute MMBE and confirm that the unrestricted stock quantity at the plant/storage location reflects the correct balance after goods receipt posting",
    "Run MB51 (Material Document List) to verify that the goods issue document has been successfully posted",
    "Check MD04 (Stock/Requirements List) to confirm that reservations and stock commitments are correctly updated after the posting"
  ],
  "escalation_trigger": {
    "escalate_to": "L2 Support",
    "conditions": [
      "Stock deficit persists even after verified goods receipt postings",
      "Negative stock configuration requires system-level changes (SPRO/OMB2)",
      "Stock discrepancy is identified between physical inventory and SAP stock (requires inventory reconciliation)",
      "The issue is related to WM/EWM integration where transfer orders are not updating stock correctly",
      "Multiple materials or plants are affected by the same deficit issue",
      "A custom enhancement or user exit is suspected to be blocking goods issue postings",
      "Stock is showing correctly in MMBE but goods issue still fails (possible program or configuration bug)",
      "Physical inventory count (MI01/MI04/MI07) is required to reconcile stock differences"
    ]
  },
  "resolution_status": "Resolvable at L1 (Stock/GR issues); L2 for Config/WM Issues"
}
```
</details>

### base (verdict: Incorrect)

```json
{
  "sap_module": "MM",
  "issue_level": "L2",
  "priority": "Medium",
  "probable_root_causes": [
    "Material master record extension to plant and storage location is missing or incorrect",
    "Movement type configuration is not properly set",
    "User authorization for goods movements is not granted"
  ],
  "primary_tcode": "MB1A",
  "related_tcodes": [
    "MIGO",
    "MB1A"
  ],
  "resolution_category": "Technical",
  "resolution_steps": [
    {
      "title": "Verify Material Master Record Extension",
      "steps": [
        "Check if the material master record is correctly extended to the plant and storage location",
        "Correct the extension if necessary"
      ]
    },
    {
      "title": "Configure Movement Type",
      "steps": [
        "Ensure the movement type is correctly configured",
        "Correct the configuration if necessary"
      ]
    },
    {
      "title": "Grant User Authorization",
      "steps": [
        "Review user authorization settings",
        "Grant the required authorization if necessary"
      ]
    }
  ],
  "verification_steps": [
    "Review the material master record extension",
    "Check the movement type configuration",
    "Verify user authorization settings"
  ],
  "escalation_trigger": {
    "escalate_to": "Technical Support",
    "conditions": [
      "Material master record extension is missing or incorrect",
      "Movement type configuration is not properly set",
      "User authorization is not granted"
    ]
  },
  "resolution_status": "Resolvable at L2"
}
```

### finetuned (verdict: Incorrect)

```text
{"sap_module": "MM", "issue_level": "L1", "priority": "High", "probable_root_causes": ["The material is restricted for unrestricted use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect material number or document number", "The stock level at the requested storage location is insufficient", "The material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered a quantity that exceeds the maximum allowed quantity for the material and storage location combination", "The goods issue or stock transfer was initiated without authorization", "The material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code", "The material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU)", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU)", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the unrestricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for restricted-use (RU) and the user is trying to issue or transfer a quantity that exceeds the available stock in the restricted-use storage location", "The user entered an incorrect storage location code and the material is restricted for unrestricted-use (RU) and the user is trying
```
