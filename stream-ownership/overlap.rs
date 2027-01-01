        // Hold a notification stream open across a completely separate request.
        // Receiving the notification is the barrier before we send the ping.
        #[tokio::test]
        async fn listener_keeps_its_cursor_during_a_ping() {
            let mut wrong = Vec::new();
            for (case, field) in [
                ("no-id", ""),
                ("set", "id: post-3\n"),
                ("clear", "id:\n"),
                ("set-only", "id: post-3\n\n"),
                ("clear-only", "id:\n\n"),
            ] {
                let reply = format!("{field}data: {REPLY}\n\n");
                let mut server = serve_with_note(Vec::new(), vec![reply.into_bytes()], true).await;
                let mut transport = connect(&mut server).await;
                let note = next_frame(&mut transport).await;
                assert_eq!(note["method"], "notifications/message");
                assert_eq!(note["params"]["data"], "x");
                settle_request(&mut transport, 0, Settled::Reply).await;
                server.release.notify_one();
                let resumed = server.next_get().await;
                println!("GET get-7, POST {case}, next GET {resumed:?}");
                if resumed.as_deref() != Some("get-7") {
                    wrong.push(case);
                }
            }
            assert!(wrong.is_empty(), "listener cursor changed in {wrong:?}");
        }
