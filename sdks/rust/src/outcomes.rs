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

fn text(value: &Option<String>) -> &str {
    value.as_deref().unwrap_or("")
}

fn missing(reason: &str) -> AssessmentGap {
    AssessmentGap {
        status: "UNKNOWN".into(),
        reason_codes: vec![reason.into()],
        ..Default::default()
    }
}

fn matches_commit(expected: &Option<String>, actual: &Option<String>) -> bool {
    !text(actual).is_empty()
        && expected
            .as_ref()
            .is_none_or(|v| v.eq_ignore_ascii_case(text(actual)))
}

fn usable_code(review: &CustomerReviewDetail) -> Option<&CustomerCodeAssessment> {
    let code = review.code_assessment.as_ref()?;
    if text(&code.id).is_empty()
        || !CODE_STATES.contains(&text(&code.status))
        || !matches_commit(&review.head_commit_sha, &code.head_commit_sha)
        || !matches_commit(&review.base_commit_sha, &code.base_commit_sha)
        || code
            .findings
            .as_ref()?
            .iter()
            .any(|f| text(&f.risk_domain) == WITHHELD_MARKER)
    {
        return None;
    }
    Some(code)
}

fn code_gap(review: &CustomerReviewDetail) -> Option<AssessmentGap> {
    let Some(code) = usable_code(review) else {
        return Some(missing("CODE_ASSESSMENT_UNAVAILABLE"));
    };
    let mut reasons = code.reason_codes.clone().unwrap_or_default();
    if !text(&code.incompleteness_kind).is_empty() {
        reasons.push(text(&code.incompleteness_kind).into())
    }
    if reasons.is_empty() {
        if text(&code.status) == "COMPLETED" {
            return None;
        }
        reasons.push("CODE_ASSESSMENT_STATE_UNAVAILABLE".into());
    }
    Some(AssessmentGap {
        assessment_id: code.id.clone(),
        status: text(&code.status).into(),
        reason_codes: reasons,
        incompleteness_kind: code.incompleteness_kind.clone(),
        ..Default::default()
    })
}

fn environment_gap(a: &CustomerAssessment) -> Option<AssessmentGap> {
    let mut reasons = a.reason_codes.clone().unwrap_or_default();
    for reason in [&a.incompleteness_kind, &a.release_evidence_gap] {
        if !text(reason).is_empty() {
            reasons.push(text(reason).into())
        }
    }
    let checks = a.checks.as_ref();
    let families = checks.and_then(|c| c.families.as_deref());
    let unresolved: Vec<_> = families
        .unwrap_or_default()
        .iter()
        .filter(|f| {
            !COMPLETE_CHECKS.contains(&text(&f.outcome))
                || !COMPLETE_LIFECYCLES.contains(&text(&f.lifecycle))
        })
        .map(|f| CheckGap {
            name: f.name.clone(),
            outcome: f.outcome.clone(),
            lifecycle: f.lifecycle.clone(),
            unresolved_reason: f.unresolved_reason.clone(),
            detail: f.detail.clone(),
        })
        .collect();
    if checks.and_then(|c| c.receipt_recorded) != Some(true) {
        reasons.push("CHECK_RECEIPT_ABSENT".into())
    } else if families.is_none()
        || !unresolved.is_empty()
        || !checks.is_some_and(|c| COMPLETE_CHECKS.contains(&text(&c.status)))
    {
        reasons.push("CHECKS_UNRESOLVED".into())
    }
    let status = text(&a.status);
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
        assessment_id: a.id.clone(),
        status: status.into(),
        reason_codes: reasons,
        incompleteness_kind: a.incompleteness_kind.clone(),
        release_evidence_gap: a.release_evidence_gap.clone(),
        checks: unresolved,
    })
}

pub(super) fn assessment_gaps(review: &CustomerReviewDetail) -> Vec<AssessmentGap> {
    let items = review.assessments.as_deref().unwrap_or_default();
    if review.assessments.is_some() && items.is_empty() && review.assessment_count == Some(0) {
        return code_gap(review).into_iter().collect();
    }
    let mut gaps: Vec<_> = items.iter().filter_map(environment_gap).collect();
    if review.assessments.is_none() || review.assessment_count != Some(items.len() as i64) {
        gaps.push(missing("ASSESSMENT_HISTORY_UNAVAILABLE"))
    }
    gaps
}

fn add_review_causes(review: &CustomerReviewDetail, gaps: &mut Vec<AssessmentGap>) {
    let mut seen = HashSet::new();
    for gap in gaps.iter() {
        seen.extend(gap.reason_codes.iter());
        seen.extend(
            gap.checks
                .iter()
                .filter_map(|c| c.unresolved_reason.as_ref()),
        );
    }
    let mut reasons = vec![];
    if text(&review.status) == "INCOMPLETE" {
        for code in review.incomplete_causes.iter().flatten() {
            if !code.is_empty() && seen.insert(code) {
                reasons.push(code.clone())
            }
        }
    }
    if reasons.is_empty() && gaps.is_empty() {
        reasons.push("REVIEW_STATE_UNAVAILABLE".into())
    }
    if !reasons.is_empty() {
        gaps.push(AssessmentGap {
            status: text(&review.status).into(),
            reason_codes: reasons,
            ..Default::default()
        })
    }
}

/// A pending review has no terminal status.
pub fn summarize_review(
    review: &CustomerReviewDetail,
) -> Option<(&'static str, Vec<AssessmentGap>)> {
    let state = text(&review.status);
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
