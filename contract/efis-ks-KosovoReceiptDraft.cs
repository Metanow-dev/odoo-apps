using System.Globalization;
using Efis.Core.Documents;
using Efis.Gateway.Kosovo;

namespace Efis.Api.Documents.Kosovo;

/// <summary>
/// Why a submission cannot become a Kosovo receipt. Every code here is published in the
/// country profile (<c>GET /v1/profiles/XK</c>) as the refusal of a named rule, so a client
/// reads the rule rather than discovering the code.
/// </summary>
public static class KosovoReceiptRefusals
{
    /// <summary>The country declares an extension and the submission carries none.</summary>
    public const string ExtensionRequired = "extension_required";

    /// <summary>A field the submission carries that a Kosovo receipt has no place for.</summary>
    public const string FieldNotOnAReceipt = "field_not_on_a_receipt";

    public const string KindUnknown = "receipt_kind_unknown";

    public const string OriginalRequired = "original_receipt_required";

    public const string OriginalNotForASale = "original_receipt_not_for_a_sale";

    /// <summary>A line of a cancellation or a return names no line of the original.</summary>
    public const string OriginalLineRequired = "original_line_required";

    /// <summary>No receipt of this business carries the original's NUIKF (the store's own code).</summary>
    public const string OriginalNotFound = "original_not_found";

    /// <summary>The original's NUIKF and its fiscal number name different receipts.</summary>
    public const string OriginalMismatch = "original_receipt_mismatch";

    public const string LinesRequired = "lines_required";

    public const string ExtensionLinesMismatch = "extension_lines_do_not_match_the_lines";

    public const string LineAmountsRequired = "line_amounts_required";

    public const string TotalsRequired = "totals_required";

    public const string PaymentsRequired = "payments_required";

    public const string RegistryCodeRequired = "registry_code_required";

    public const string IssuerVatStatusRequired = "issuer_vat_status_required";

    /// <summary>Every rule the coupon builder applies, with the fields it refused in the detail.</summary>
    public const string Invalid = "document_invalid";

    /// <summary>The conformance profile the submission declared does not admit a feature it uses.</summary>
    public const string FeatureNotAdmitted = "profile_feature_not_admitted";

    /// <summary>
    /// A receipt that is not from the special block states its own issue time: efis stamps it
    /// from its own clock (DEV-2595), so a till's clock never dates a receipt.
    /// </summary>
    public const string IssuedAtNotStated = "issued_at_set_by_efis";

    /// <summary>A special-block receipt names no incident, no serial, or no time written on the paper.</summary>
    public const string SpecialBlockIncomplete = "special_block_incomplete";

    /// <summary>The incident is not one of this point of sale's.</summary>
    public const string IncidentNotFound = "device_incident_not_found";

    /// <summary>The paper's time is before the device stopped, after it was restored, or in the future.</summary>
    public const string OutsideTheIncident = "special_block_time_outside_the_incident";

    /// <summary>Another receipt of this point of sale was already registered under the serial.</summary>
    public const string SerialTaken = "special_block_serial_taken";

    /// <summary>The country's calendar has no special block (no device-failure registration window).</summary>
    public const string SpecialBlockNotApplicable = "special_block_not_applicable";
}

/// <summary>
/// Turns a submission into the canonical document and the Kosovo receipt context its coupon is
/// built from (design 09; BUILD_SPEC 13.2: country-specific data travels in a typed extension
/// validated against the profile). It translates and refuses what it cannot translate; every
/// rule about the receipt itself belongs to <see cref="KosovoReceiptSealer"/> and the coupon
/// builder, so there is one place those rules live.
///
/// It computes no amount the till should state. ATK's reference material "does not show how to
/// calculate tax" (<c>spec/contract/atk-2026-07-24/README.md</c>), so efis infers no rounding
/// rule for Kosovo: each line states its untaxed amount and its tax, the receipt states its
/// untaxed and tax totals, and the coupon builder refuses a receipt whose parts do not add up.
/// Albania derives those from its own rule (DEV-1857); Kosovo has no such rule to read, and a
/// guessed one would change the amounts the NUIKF and the QR cover.
/// </summary>
public static class KosovoReceiptDraft
{
    /// <summary>What a Kosovo receipt is built from, once it can be built.</summary>
    /// <param name="Correction">
    /// On a cancellation or a return: the original as the till named it, and what each line takes
    /// back. The intake finds the original in the store and completes the document from it.
    /// </param>
    /// <param name="Block">
    /// On a receipt written on paper from the special block (DEV-2582): its incident and the serial
    /// on the paper, checked against the store before a number exists and recorded in the
    /// transaction that numbers it.
    /// </param>
    public sealed record Draft(
        CanonicalDocument Document,
        KosovoReceiptContext Context,
        string PaymentClass,
        Correction? Correction = null,
        SpecialBlock? Block = null);

    /// <summary>A paper receipt of the special block: the incident it was written under and its printed serial.</summary>
    public sealed record SpecialBlock(Guid IncidentId, string Serial);

    /// <summary>
    /// The original a cancellation or a return names (DEV-2578, DEV-2579): its NUIKF and its
    /// number, which must be one receipt of this business, and per line the original's line and
    /// how much of it is taken back.
    /// </summary>
    /// <param name="Kind">
    /// A <see cref="Efis.Persistence.ReceiptCorrectionKinds"/> value: which of the two the activity
    /// log names it as (DEV-2590). Read from the coupon type's wire value, never from its label.
    /// </param>
    public sealed record Correction(string OriginalSecurityCode, ulong OriginalFiscalNumber, IReadOnlyList<Efis.Persistence.ReceiptCorrectionLine> Lines, string Kind);

    /// <summary>
    /// The fields of the shared envelope a Kosovo receipt has no place for. ATK's coupon carries
    /// no buyer, no correction reference of Albania's shape, no fee, no supply period and no
    /// e-invoice part (<c>models.proto</c>), so a submission that carries one is refused rather
    /// than issued with it silently dropped. Whether a Kosovo receipt can name a buyer at all is
    /// asked in DEV-2561.
    /// </summary>
    private static IEnumerable<string> Unplaced(SubmitDocumentRequest body)
    {
        if (body.Buyer is not null || body.BuyerRequired || body.BuyerPresent)
        {
            yield return "buyer";
        }

        if (body.Corrects is not null)
        {
            // The original of a cancel or a return is named by its fiscal number, in the
            // extension: ATK's ReferenceNo is the original coupon's number.
            yield return "corrects";
        }

        foreach (var (name, present) in new (string Name, bool Present)[]
        {
            ("summarises", body.Summarises is { Count: > 0 }),
            ("writesOff", body.WritesOff is not null),
            ("fees", body.Fees is { Count: > 0 }),
            ("consumptionTaxes", body.ConsumptionTaxes is { Count: > 0 }),
            ("supplyPeriod", body.SupplyPeriod is not null),
            ("einvoice", body.Einvoice is not null),
            ("electronic", body.Electronic == true),
            ("selfIssued", body.SelfIssued),
            ("selfIssueKind", !string.IsNullOrWhiteSpace(body.SelfIssueKind)),
            ("reverseCharge", body.ReverseCharge),
            ("goodsExport", body.GoodsExport),
            ("importCustomsNumber", !string.IsNullOrWhiteSpace(body.ImportCustomsNumber)),
            ("customsReleasedAt", !string.IsNullOrWhiteSpace(body.CustomsReleasedAt)),
            ("projectReference", !string.IsNullOrWhiteSpace(body.ProjectReference)),
            ("paymentDueDate", body.PaymentDueDate is not null),
        })
        {
            if (present)
            {
                yield return name;
            }
        }
    }

    public static (Draft? Draft, IssueResult.Rejected? Refusal) Build(
        SubmitDocumentRequest body,
        string tenantTaxId,
        DateTimeOffset issuedAt,
        KosovoProfile profile,
        Efis.Api.Profiles.ConformanceProfile? conformance = null,
        string? sefIdentifier = null)
    {
        ArgumentNullException.ThrowIfNull(body);
        ArgumentNullException.ThrowIfNull(profile);

        var unplaced = Unplaced(body).ToArray();
        if (unplaced.Length > 0)
        {
            return Refused(
                KosovoReceiptRefusals.FieldNotOnAReceipt,
                $"A Kosovo receipt has no place for {string.Join(", ", unplaced)}; the coupon ATK receives carries no such field.");
        }

        var extension = body.Extension;
        if (extension is null)
        {
            return Refused(
                KosovoReceiptRefusals.ExtensionRequired,
                "A Kosovo receipt carries the extension its country profile declares: kind, location, the line categories and the amounts the till states.");
        }

        if (body.IssuerInVat is null)
        {
            // Not inferred, as in Albania: whether the issuer is in VAT decides whether tax may
            // appear at all, and the tenant record does not hold it.
            return Refused(KosovoReceiptRefusals.IssuerVatStatusRequired, null);
        }

        // Only a paper receipt of the special block carries a time the till states: the one
        // written on the paper (AI MF 01/2026 Art. 45). Every other receipt is dated by efis's
        // clock, never by the till's (DEV-2595).
        SpecialBlock? block = null;
        if (extension.SpecialBlock is { } paper)
        {
            var serial = paper.Serial?.Trim();
            if (paper.IncidentId is not { } incident || incident == Guid.Empty
                || !Efis.Persistence.SpecialBlockReceiptRecord.IsSerial(serial)
                || body.IssuedAt is null)
            {
                return Refused(
                    KosovoReceiptRefusals.SpecialBlockIncomplete,
                    $"A receipt from the special block names its incident (extension.specialBlock.incidentId), the serial printed on the paper "
                    + $"(extension.specialBlock.serial, at most {Efis.Persistence.SpecialBlockReceiptRecord.SerialLimit} characters) and the time written on it (issuedAt).");
            }

            block = new SpecialBlock(incident, serial!);
        }
        else if (body.IssuedAt is not null)
        {
            return Refused(
                KosovoReceiptRefusals.IssuedAtNotStated,
                "efis dates a receipt from its own clock; leave issuedAt out. Only a receipt registered from the special block states the time written on its paper.");
        }

        var kind = profile.CouponTypes.FirstOrDefault(type =>
            string.Equals(type.Code, extension.Kind?.Trim(), StringComparison.OrdinalIgnoreCase));
        if (kind is null)
        {
            return Refused(
                KosovoReceiptRefusals.KindUnknown,
                $"kind is {string.Join(", ", profile.CouponTypes.Select(type => type.Code.ToLowerInvariant()))}.");
        }

        ulong? original = null;
        var stated = extension.OriginalFiscalNumber?.Trim();
        if (!string.IsNullOrEmpty(stated))
        {
            if (!ulong.TryParse(stated, NumberStyles.None, CultureInfo.InvariantCulture, out var parsed) || parsed == 0)
            {
                return Refused(KosovoReceiptRefusals.OriginalRequired, "originalFiscalNumber is the original receipt's fiscal number, a positive whole number.");
            }

            original = parsed;
        }

        // DEV-2590: a coupon type that takes back an earlier receipt is logged as a return or a
        // cancellation. The profile is data, so a correcting type this code cannot name is refused
        // here, before a number exists, rather than issued under a log line that would mislabel it.
        string? correctionKind = null;
        if (kind.NeedsReference)
        {
            correctionKind = CorrectionKindOf(kind);
            if (correctionKind is null)
            {
                return Refused(
                    KosovoReceiptRefusals.KindUnknown,
                    $"A {kind.Code.ToLowerInvariant()} corrects an earlier receipt, and efis logs only a return or a cancellation.");
            }
        }

        if (kind.NeedsReference && original is null)
        {
            return Refused(
                KosovoReceiptRefusals.OriginalRequired,
                $"A {kind.Code.ToLowerInvariant()} names the original receipt's fiscal number in extension.originalFiscalNumber.");
        }

        var originalCode = extension.OriginalSecurityCode?.Trim();
        if (!kind.NeedsReference && (original is not null || !string.IsNullOrEmpty(originalCode)))
        {
            return Refused(KosovoReceiptRefusals.OriginalNotForASale, "A sale names no original receipt.");
        }

        if (kind.NeedsReference && string.IsNullOrEmpty(originalCode))
        {
            // The NUIKF is how the original is found and printed (DEV-2578): ATK's coupon carries
            // only its number, and a number alone does not identify it on paper.
            return Refused(
                KosovoReceiptRefusals.OriginalRequired,
                $"A {kind.Code.ToLowerInvariant()} names the original receipt's NUIKF in extension.originalSecurityCode, as well as its fiscal number.");
        }

        var lines = body.Lines;
        if (lines is null || lines.Count == 0)
        {
            return Refused(KosovoReceiptRefusals.LinesRequired, "A receipt has at least one line.");
        }

        var extensionLines = extension.Lines;
        if (extensionLines is null || extensionLines.Count != lines.Count)
        {
            return Refused(
                KosovoReceiptRefusals.ExtensionLinesMismatch,
                $"extension.lines carries one entry per line, in line order: {lines.Count} expected, {extensionLines?.Count ?? 0} sent.");
        }

        if (body.Payments is not { Count: > 0 })
        {
            return Refused(KosovoReceiptRefusals.PaymentsRequired, "A receipt states its payments, each with its method and amount.");
        }

        if (body.Total is null || extension.UntaxedTotal is null || extension.TaxTotal is null)
        {
            return Refused(
                KosovoReceiptRefusals.TotalsRequired,
                "A Kosovo receipt states total, extension.untaxedTotal and extension.taxTotal; efis checks they add up to the lines and never computes them.");
        }

        var registry = new[]
        {
            ("businessUnitCode", body.BusinessUnitCode),
            ("deviceCode", body.DeviceCode),
            ("operatorCode", body.OperatorCode),
            ("softwareCode", body.SoftwareCode),
        };
        var missing = registry.Where(code => string.IsNullOrWhiteSpace(code.Item2)).Select(code => code.Item1).ToArray();
        if (missing.Length > 0)
        {
            return Refused(
                KosovoReceiptRefusals.RegistryCodeRequired,
                $"A Kosovo receipt names its branch, its point of sale, its operator and the software: {string.Join(", ", missing)} missing.");
        }

        var documentLines = new List<DocumentLine>(lines.Count);
        var categories = new List<string>(lines.Count);
        var takenBack = new List<Efis.Persistence.ReceiptCorrectionLine>(kind.NeedsReference ? lines.Count : 0);
        for (var i = 0; i < lines.Count; i++)
        {
            var line = lines[i];
            var part = extensionLines[i];
            if (kind.NeedsReference && part.OriginalLineIndex is not { } index)
            {
                return Refused(
                    KosovoReceiptRefusals.OriginalLineRequired,
                    $"extension.lines[{i}].originalLineIndex names the line of the original receipt this line takes back.");
            }

            if (!kind.NeedsReference && part.OriginalLineIndex is not null)
            {
                return Refused(KosovoReceiptRefusals.OriginalNotForASale, $"extension.lines[{i}]: a sale takes back no line of an earlier receipt.");
            }

            if (kind.NeedsReference && line.Quantity is { } taken)
            {
                // The ledger checks the index and the quantity against the original, under its
                // lock, before a number is allocated (DocumentIssuer.IssueReceiptAsync).
                takenBack.Add(new Efis.Persistence.ReceiptCorrectionLine(part.OriginalLineIndex!.Value, taken));
            }
            if (part.UntaxedAmount is null || part.TaxAmount is null
                || line.Quantity is null || line.UnitPriceAfterTax is null || line.UnitPriceBeforeTax is null
                || line.TaxRate is null)
            {
                return Refused(
                    KosovoReceiptRefusals.LineAmountsRequired,
                    $"lines[{i}] states quantity, unitPriceBeforeTax, unitPriceAfterTax and taxRate, and extension.lines[{i}] states untaxedAmount and taxAmount.");
            }

            documentLines.Add(new DocumentLine(
                line.Description?.Trim() ?? "",
                line.Unit?.Trim() ?? "",
                line.Quantity.Value,
                line.UnitPriceBeforeTax.Value,
                line.UnitPriceAfterTax.Value,
                // The line total is the sum of what the till stated, which is exact addition and
                // not a rounding rule: the coupon builder refuses a line whose parts do not add
                // up to it, and a receipt whose lines do not add up to its totals.
                part.UntaxedAmount.Value + part.TaxAmount.Value,
                // Carried, not applied: a Kosovo line's unit prices are the ones charged, after
                // any discount (ATK's Price is what the customer paid), and the coupon has no
                // field for the discount itself. Albania takes the percentage off the prices
                // instead (DEV-2471). Kept on the stored document so what the till said is what
                // the receipt prints, rather than dropped.
                line.DiscountPercent,
                line.TaxRate.Value,
                string.IsNullOrWhiteSpace(line.ExemptionReason) ? null : line.ExemptionReason.Trim(),
                part.UntaxedAmount.Value,
                part.TaxAmount.Value,
                string.IsNullOrWhiteSpace(line.ItemCode) ? null : line.ItemCode.Trim()));
            categories.Add(part.Category?.Trim() ?? "");
        }

        var payments = new List<DocumentPayment>(body.Payments.Count);
        foreach (var payment in body.Payments)
        {
            if (payment.Amount is null || string.IsNullOrWhiteSpace(payment.Method))
            {
                return Refused(KosovoReceiptRefusals.PaymentsRequired, "Each payment states its method and its amount.");
            }

            payments.Add(new DocumentPayment(
                payment.Method.Trim(),
                payment.Amount.Value,
                string.IsNullOrWhiteSpace(payment.Currency) ? profile.Currency.Code : payment.Currency.Trim(),
                payment.ExchangeRate,
                null));
        }

        // efis's own label on its record of the receipt, for the books it keeps and the lists it
        // shows; it is not an ATK field and it does not reach the coupon, which carries the
        // payment types themselves. A receipt is sold at a point of sale, so it is cash-class,
        // as a card paid at an Albanian till is (PaymentGroups: BANKNOTE, CARD, CHECK and the
        // rest are one group). Kosovo's one sequence is not split by it either (per_business).
        const string paymentClass = Efis.Persistence.PaymentClasses.Cash;

        var context = new KosovoReceiptContext(
            kind.Code,
            original,
            extension.Location?.Trim() ?? "",
            categories,
            extension.BusinessUnitAddress?.Trim() ?? "",
            // efis's own identifier, from configuration, never from the till (DEV-2601): the
            // till does not decide which certified software issued the receipt. While it is
            // not configured the coupon builder refuses every receipt (sefIdentifier).
            sefIdentifier?.Trim() ?? "",
            extension.TotalDiscount ?? 0m,
            string.IsNullOrWhiteSpace(extension.CancellationReason) ? null : extension.CancellationReason.Trim());

        var document = new CanonicalDocument(
            new DocumentIdentity("", "", body.ClientReference?.Trim() ?? "", null, null, null),
            issuedAt,
            new DocumentClassification(
                paymentClass,
                body.Simplified ?? false,
                null,
                false,
                body.IssuerInVat.Value ? "true" : "false",
                false),
            new RegistryContext(
                body.BusinessUnitCode!.Trim(),
                body.OperatorCode!.Trim(),
                body.SoftwareCode!.Trim(),
                body.DeviceCode!.Trim()),
            new DocumentParties(
                new Party(
                    tenantTaxId,
                    body.Seller?.Name?.Trim() ?? "",
                    body.Seller?.Address?.Trim(),
                    body.Seller?.Town?.Trim(),
                    string.IsNullOrWhiteSpace(body.Seller?.CountryCode) ? Efis.Persistence.Jurisdictions.Kosovo : body.Seller.CountryCode.Trim()),
                null),
            documentLines,
            payments,
            new DocumentTotals(extension.UntaxedTotal.Value, extension.TaxTotal.Value, body.Total.Value, null, null),
            new DocumentReferences(null, null, null, null, null));

        var refusal = Conformance(conformance, extension, kind);
        return refusal is not null
            ? (null, refusal)
            : (new Draft(
                document,
                context,
                paymentClass,
                kind.NeedsReference ? new Correction(originalCode!, original!.Value, takenBack, correctionKind!) : null,
                block), null);
    }

    /// <summary>
    /// Which kind of correction a coupon type is, by its wire value in ATK's <c>models.proto</c>
    /// (<c>Cancel = 2</c>, <c>Return = 3</c>). Null for any other type: a sale corrects nothing, and
    /// a correcting type the profile might list later is not guessed at.
    /// </summary>
    private static string? CorrectionKindOf(CouponTypeEntry kind) => kind.Wire switch
    {
        (int)Atk.CouponType.Cancel => Efis.Persistence.ReceiptCorrectionKinds.Cancellation,
        (int)Atk.CouponType.Return => Efis.Persistence.ReceiptCorrectionKinds.Return,
        _ => null,
    };

    /// <summary>
    /// The receipt against the conformance profile it declared (BUILD_SPEC 7.3). Kosovo's
    /// features are its own: cancelling or returning an earlier receipt, and a receipt-wide
    /// discount. What the profile does with each is read from its rows; nothing is evaluated.
    /// </summary>
    private static IssueResult.Rejected? Conformance(
        Efis.Api.Profiles.ConformanceProfile? profile,
        DocumentExtensionInput extension,
        CouponTypeEntry kind)
    {
        if (profile is null)
        {
            return null;
        }

        (string Feature, bool Used)[] used =
        [
            (Efis.Api.Profiles.DocumentFeatures.Corrective, kind.NeedsReference),
            (Efis.Api.Profiles.DocumentFeatures.Discount, extension.TotalDiscount is > 0m),
        ];

        foreach (var (feature, isUsed) in used)
        {
            if (isUsed
                && profile.Find(feature) is { } row
                && row.Admission == Efis.Api.Profiles.FeatureAdmissions.Refused)
            {
                return new IssueResult.Rejected(
                    KosovoReceiptRefusals.FeatureNotAdmitted,
                    $"The {profile.Name} profile does not admit {feature} ({string.Join(", ", row.Fields)}). "
                    + "Declare a profile that does, or leave the fields out.");
            }
        }

        return null;
    }

    private static (Draft?, IssueResult.Rejected?) Refused(string code, string? detail)
        => (null, new IssueResult.Rejected(code, detail));
}
