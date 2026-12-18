use super::*;

pub struct ReviewOutcome {
    pub status: &'static str,
    pub review: Option<CustomerReviewDetail>,
    pub review_url: String,
    pub gaps: Vec<AssessmentGap>,
    pub reason: Option<String>,
}

#[derive(Serialize, Default)]
pub struct AssessmentGap {
    pub assessment_id: Option<String>,
    pub status: String,
    pub reason_codes: Vec<String>,
    pub incompleteness_kind: Option<String>,
    pub release_evidence_gap: Option<String>,
    pub checks: Vec<CheckGap>,
}

#[derive(Serialize)]
pub struct CheckGap {
    pub name: Option<String>,
    pub outcome: Option<String>,
    pub lifecycle: Option<String>,
    pub unresolved_reason: Option<String>,
    pub detail: Option<String>,
}

fn missing(reason: &str) -> AssessmentGap {
    AssessmentGap {
        status: "UNKNOWN".into(),
        reason_codes: vec![reason.into()],
        ..Default::default()
    }
}

fn matches_commit(expected: &Nullable<String>, actual: &str) -> bool {
    !actual.is_empty()
        && expected
            .as_ref()
            .is_none_or(|v| v.eq_ignore_ascii_case(actual))
}

fn usable_code(review: &CustomerReviewDetail) -> Option<&CustomerCodeAssessment> {
    let code = review.code_assessment.as_ref()?;
    if code.id.is_empty()
        || !CODE_STATES.contains(&code.status.as_str())
        || !matches_commit(&review.head_commit_sha, &code.head_commit_sha)
        || !matches_commit(&review.base_commit_sha, &code.base_commit_sha)
        || code
            .findings
            .iter()
            .any(|f| f.risk_domain == WITHHELD_MARKER)
    {
        return None;
    }
    Some(code)
}

fn code_gap(review: &CustomerReviewDetail) -> Option<AssessmentGap> {
    let Some(code) = usable_code(review) else {
        return Some(missing("CODE_ASSESSMENT_UNAVAILABLE"));
    };
    let mut reasons = code.reason_codes.as_ref().cloned().unwrap_or_default();
    if !code
        .incompleteness_kind
        .as_ref()
        .map_or("", String::as_str)
        .is_empty()
    {
        reasons.push(
            code.incompleteness_kind
                .as_ref()
                .map_or("", String::as_str)
                .into(),
        )
    }
    if reasons.is_empty() {
        if code.status.as_str() == "COMPLETED" {
            return None;
        }
        reasons.push("CODE_ASSESSMENT_STATE_UNAVAILABLE".into());
    }
    Some(AssessmentGap {
        assessment_id: Some(code.id.clone()),
        status: code.status.as_str().into(),
        reason_codes: reasons,
        incompleteness_kind: code.incompleteness_kind.as_ref().cloned(),
        ..Default::default()
    })
}

fn environment_gap(a: &CustomerAssessment) -> Option<AssessmentGap> {
    let mut reasons = a.reason_codes.as_ref().cloned().unwrap_or_default();
    for reason in [&a.incompleteness_kind, &a.release_evidence_gap] {
        if !reason.as_ref().map_or("", String::as_str).is_empty() {
            reasons.push(reason.as_ref().map_or("", String::as_str).into())
        }
    }
    let checks = &a.checks;
    let unresolved: Vec<_> = checks
        .families
        .iter()
        .filter(|f| {
            !COMPLETE_CHECKS.contains(&f.outcome.as_str())
                || !COMPLETE_LIFECYCLES.contains(&f.lifecycle.as_str())
        })
        .map(|f| CheckGap {
            name: Some(f.name.clone()),
            outcome: Some(f.outcome.clone()),
            lifecycle: Some(f.lifecycle.to_string()),
            unresolved_reason: f.unresolved_reason.as_ref().map(ToString::to_string),
            detail: f.detail.as_ref().cloned(),
        })
        .collect();
    if !checks.receipt_recorded {
        reasons.push("CHECK_RECEIPT_ABSENT".into())
    } else if !unresolved.is_empty() || !COMPLETE_CHECKS.contains(&checks.status.as_str()) {
        reasons.push("CHECKS_UNRESOLVED".into())
    }
    let status = a.status.as_str();
    if reasons.is_empty() {
        if status == "COMPLETED" {
            return None;
        }
        let fallback = if ASSESSMENT_STATES.contains(&status) {
            "ASSESSMENT_RESULT_UNAVAILABLE"
        } else {
            "UNKNOWN_ASSESSMENT_STATUS"
        };
        reasons.push(fallback.into());
    }
    Some(AssessmentGap {
        assessment_id: Some(a.id.clone()),
        status: status.into(),
        reason_codes: reasons,
        incompleteness_kind: a.incompleteness_kind.as_ref().cloned(),
        release_evidence_gap: a.release_evidence_gap.as_ref().cloned(),
        checks: unresolved,
    })
}

pub(super) fn assessment_gaps(review: &CustomerReviewDetail) -> Vec<AssessmentGap> {
    let items = &review.assessments;
    if items.is_empty() && review.assessment_count == 0 {
        return code_gap(review).into_iter().collect();
    }
    let mut gaps: Vec<_> = items.iter().filter_map(environment_gap).collect();
    if review.assessment_count != items.len() as i64 {
        gaps.push(missing("ASSESSMENT_HISTORY_UNAVAILABLE"))
    }
    gaps
}

fn add_review_causes(review: &CustomerReviewDetail, gaps: &mut Vec<AssessmentGap>) {
    let mut seen = HashSet::new();
    for gap in gaps.iter() {
        seen.extend(gap.reason_codes.iter().map(String::as_str));
        seen.extend(
            gap.checks
                .iter()
                .filter_map(|c| c.unresolved_reason.as_deref()),
        );
    }
    let mut reasons = vec![];
    if review.status.as_str() == "INCOMPLETE" {
        for code in review.incomplete_causes.iter().flatten() {
            if !code.as_str().is_empty() && seen.insert(code.as_str()) {
                reasons.push(code.to_string())
            }
        }
    }
    if reasons.is_empty() && gaps.is_empty() {
        reasons.push("REVIEW_STATE_UNAVAILABLE".into())
    }
    if !reasons.is_empty() {
        gaps.push(AssessmentGap {
            status: review.status.as_str().into(),
            reason_codes: reasons,
            ..Default::default()
        })
    }
}

/// A pending review has no terminal status.
pub fn summarize_review(
    review: &CustomerReviewDetail,
) -> Option<(&'static str, Vec<AssessmentGap>)> {
    let state = review.status.as_str();
    if PENDING.contains(&state) {
        return None;
    }
    let mut gaps = assessment_gaps(review);
    if let Some(status) = terminal(state) {
        return Some((status, gaps));
    }
    if state != "COMPLETED" {
        add_review_causes(review, &mut gaps)
    }
    Some((
        if gaps.is_empty() {
            "COMPLETED"
        } else {
            "INCOMPLETE"
        },
        gaps,
    ))
}

pub fn review_status(review: &CustomerReviewDetail) -> Option<&'static str> {
    summarize_review(review).map(|(status, _)| status)
}
