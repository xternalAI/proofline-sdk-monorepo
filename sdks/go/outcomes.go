package proofline

import (
	"slices"
	"strings"
)

// ReviewOutcome retains the last review and its diagnostics, even on timeout.
type ReviewOutcome struct {
	Status    string
	Review    *CustomerReviewDetail
	ReviewURL string
	Gaps      []AssessmentGap
	Reason    string
}

type AssessmentGap struct {
	AssessmentID       *string    `json:"assessment_id"`
	Status             string     `json:"status"`
	ReasonCodes        []string   `json:"reason_codes"`
	IncompletenessKind *string    `json:"incompleteness_kind"`
	ReleaseEvidenceGap *string    `json:"release_evidence_gap"`
	Checks             []CheckGap `json:"checks"`
}

type CheckGap struct {
	Name             string  `json:"name"`
	Outcome          string  `json:"outcome"`
	Lifecycle        string  `json:"lifecycle"`
	UnresolvedReason *string `json:"unresolved_reason"`
	Detail           *string `json:"detail"`
}

func matchesCommit(expected Nullable[string], actual string) bool {
	return actual != "" && (expected.Get() == nil || strings.EqualFold(*expected.Get(), actual))
}

func usableCode(r *CustomerReviewDetail) bool {
	a := r.CodeAssessment.Get()
	if a == nil || a.Id == "" || a.Findings == nil || !slices.Contains(code_states, string(a.Status)) {
		return false
	}
	if !matchesCommit(r.HeadCommitSha, a.HeadCommitSha) || !matchesCommit(r.BaseCommitSha, a.BaseCommitSha) {
		return false
	}
	for _, f := range a.Findings {
		if f.RiskDomain == withheld_marker {
			return false
		}
	}
	return true
}

func (g *AssessmentGap) add(reason string) {
	if reason != "" {
		g.ReasonCodes = append(g.ReasonCodes, reason)
	}
}

func (g *AssessmentGap) inspectChecks(checks *CustomerChecks) {
	if checks == nil {
		g.add("CHECK_RECEIPT_ABSENT")
		return
	}
	for _, check := range checks.Families {
		if slices.Contains(complete_checks, check.Outcome) && slices.Contains(complete_lifecycles, string(check.Lifecycle)) {
			continue
		}
		g.Checks = append(g.Checks, CheckGap{
			Name:             check.Name,
			Outcome:          check.Outcome,
			Lifecycle:        string(check.Lifecycle),
			UnresolvedReason: (*string)(check.UnresolvedReason.Get()),
			Detail:           check.Detail.Get(),
		})
	}
	if !checks.ReceiptRecorded {
		g.add("CHECK_RECEIPT_ABSENT")
	} else if checks.Families == nil || !slices.Contains(complete_checks, checks.Status) || len(g.Checks) > 0 {
		g.add("CHECKS_UNRESOLVED")
	}
}

func (o *ReviewOutcome) addGap(g AssessmentGap, fallback string) {
	if len(g.ReasonCodes) == 0 {
		if g.Status == "COMPLETED" {
			return
		}
		g.add(fallback)
	}
	if g.Checks == nil {
		g.Checks = []CheckGap{}
	}
	o.Gaps = append(o.Gaps, g)
}

func (o *ReviewOutcome) inspectAssessments(r *CustomerReviewDetail) {
	if r.Assessments != nil && len(r.Assessments) == 0 && r.AssessmentCount == 0 {
		if !usableCode(r) {
			o.addGap(AssessmentGap{Status: "UNKNOWN"}, "CODE_ASSESSMENT_UNAVAILABLE")
			return
		}
		a := r.CodeAssessment.Get()
		g := AssessmentGap{
			AssessmentID:       Ptr(a.Id),
			Status:             string(a.Status),
			ReasonCodes:        slices.Clone(val(a.ReasonCodes.Get())),
			IncompletenessKind: a.IncompletenessKind.Get(),
		}
		g.add(val(g.IncompletenessKind))
		o.addGap(g, "CODE_ASSESSMENT_STATE_UNAVAILABLE")
		return
	}
	for _, a := range r.Assessments {
		g := AssessmentGap{
			AssessmentID: Ptr(a.Id), Status: a.Status, ReasonCodes: slices.Clone(val(a.ReasonCodes.Get())),
			IncompletenessKind: a.IncompletenessKind.Get(), ReleaseEvidenceGap: a.ReleaseEvidenceGap.Get(),
		}
		g.add(val(g.IncompletenessKind))
		g.add(val(g.ReleaseEvidenceGap))
		g.inspectChecks(&a.Checks)
		fallback := "ASSESSMENT_RESULT_UNAVAILABLE"
		if !slices.Contains(assessment_states, g.Status) {
			fallback = "UNKNOWN_ASSESSMENT_STATUS"
		}
		o.addGap(g, fallback)
	}
	if r.Assessments == nil || r.AssessmentCount != int64(len(r.Assessments)) {
		o.addGap(AssessmentGap{Status: "UNKNOWN"}, "ASSESSMENT_HISTORY_UNAVAILABLE")
	}
}

func (o *ReviewOutcome) addReviewCauses(r *CustomerReviewDetail) {
	seen := map[string]bool{"": true}
	for _, g := range o.Gaps {
		for _, code := range g.ReasonCodes {
			seen[code] = true
		}
		for _, check := range g.Checks {
			seen[val(check.UnresolvedReason)] = true
		}
	}
	gap := AssessmentGap{Status: r.Status}
	if gap.Status == "INCOMPLETE" {
		for _, cause := range r.IncompleteCauses {
			code := string(cause)
			if !seen[code] {
				gap.add(code)
				seen[code] = true
			}
		}
	}
	if len(gap.ReasonCodes) > 0 || len(o.Gaps) == 0 {
		o.addGap(gap, "REVIEW_STATE_UNAVAILABLE")
	}
}

// SummarizeReview derives the outcome without polling. A pending review has an empty status.
func SummarizeReview(r *CustomerReviewDetail, reviewURL string) ReviewOutcome {
	o := ReviewOutcome{Review: r, ReviewURL: reviewURL, Gaps: []AssessmentGap{}}
	if r == nil {
		o.Status = "INCOMPLETE"
		o.Reason = "No review result is available."
		return o
	}
	o.inspectAssessments(r)
	status := r.Status
	switch {
	case slices.Contains(pending, status):
	case terminal[status] != "":
		o.Status = terminal[status]
	case status == "COMPLETED":
		o.Status = "COMPLETED"
		if len(o.Gaps) > 0 {
			o.Status = "INCOMPLETE"
		}
	default:
		o.Status = "INCOMPLETE"
		o.addReviewCauses(r)
	}
	return o
}

// ReviewStatus returns an empty status while a review is still processing.
func ReviewStatus(r CustomerReviewDetail) string { return SummarizeReview(&r, "").Status }
