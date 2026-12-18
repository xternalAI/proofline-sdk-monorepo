use proofline_sdk::*;

fn reject(page: &ExportPage) {
    let _ = CoverageUploadRequest { reports: vec![] };
    let _ = RunNowRequest {
        mode: Some(String::new()),
    };
    let _ = AskCodebaseArgs {
        question: 123,
        repository: String::new(),
        commit: None,
        organization_id: None,
    };
    let _: String = page.typed_rows().unwrap();
}
