// Las Vegas UI & Interaction Controller

document.addEventListener('DOMContentLoaded', () => {
    const game = new LasVegasGame();
    window.game = game;
    window.gameSpeed = 'normal'; // 'normal' | 'fast'

    // DOM 요소 캐싱
    const roundNumberEl = document.getElementById('round-number');
    const activePlayerBanner = document.getElementById('active-player-banner');
    const activePlayerNameEl = document.getElementById('active-player-name');
    const rollButton = document.getElementById('roll-btn');
    const diceSelectionArea = document.getElementById('dice-selection-area');
    const diceRolledContainer = document.getElementById('dice-rolled-container');
    const casinosGrid = document.getElementById('casinos-grid');
    const playersListEl = document.getElementById('players-list');
    const gameLogList = document.getElementById('game-log-list');

    // 모달 요소들
    const settlementModal = document.getElementById('settlement-modal');
    const settlementContent = document.getElementById('settlement-content');
    const nextRoundBtn = document.getElementById('next-round-btn');
    const gameOverModal = document.getElementById('game-over-modal');
    const podiumContainer = document.getElementById('podium-container');
    const restartBtn = document.getElementById('restart-btn');
    const rulesModal = document.getElementById('rules-modal');
    const rulesBtn = document.getElementById('rules-btn');
    const closeRulesBtn = document.getElementById('close-rules-btn');
    const muteBtn = document.getElementById('mute-btn');
    const speedBtn = document.getElementById('speed-btn');

    // 주사위 SVG 핍(점) 렌더러
    function createDiceSvg(number, color = '#ffffff', dotColor = '#1e293b') {
        const pips = {
            1: [{ cx: 24, cy: 24 }],
            2: [{ cx: 14, cy: 14 }, { cx: 34, cy: 34 }],
            3: [{ cx: 14, cy: 14 }, { cx: 24, cy: 24 }, { cx: 34, cy: 34 }],
            4: [{ cx: 14, cy: 14 }, { cx: 34, cy: 14 }, { cx: 14, cy: 34 }, { cx: 34, cy: 34 }],
            5: [{ cx: 14, cy: 14 }, { cx: 34, cy: 14 }, { cx: 24, cy: 24 }, { cx: 14, cy: 34 }, { cx: 34, cy: 34 }],
            6: [{ cx: 14, cy: 13 }, { cx: 34, cy: 13 }, { cx: 14, cy: 24 }, { cx: 34, cy: 24 }, { cx: 14, cy: 35 }, { cx: 34, cy: 35 }]
        };

        const pipCircles = (pips[number] || []).map(p => 
            `<circle cx="${p.cx}" cy="${p.cy}" r="3.6" fill="${dotColor}" />`
        ).join('');

        return `
            <svg class="dice-svg" viewBox="0 0 48 48" width="44" height="44">
                <rect x="2" y="2" width="44" height="44" rx="8" fill="${color}" stroke="#cbd5e1" stroke-width="1.5" />
                ${pipCircles}
            </svg>
        `;
    }

    // 통화 포맷 ($90,000)
    function formatCash(num) {
        return '$' + num.toLocaleString('en-US');
    }

    // 플레이어 목록 렌더링
    function renderPlayers() {
        playersListEl.innerHTML = '';
        game.players.forEach(p => {
            const isActive = game.getActivePlayer().id === p.id && game.state !== 'SETTLING' && !game.isGameOver;
            const li = document.createElement('div');
            li.className = `player-card ${isActive ? 'active' : ''}`;
            li.style.borderLeftColor = p.color;

            // 남은 주사위 인디케이터
            let dicePipsHtml = '';
            for (let i = 0; i < p.diceTotal; i++) {
                const isLeft = i < p.diceRemaining;
                dicePipsHtml += `<span class="player-die-dot ${isLeft ? 'available' : 'used'}" style="background-color: ${isLeft ? p.color : '#475569'}"></span>`;
            }

            li.innerHTML = `
                <div class="player-info-top">
                    <span class="player-badge" style="background-color: ${p.color}"></span>
                    <strong class="player-name">${p.name} ${p.isHuman ? '<small>(나)</small>' : ''}</strong>
                    <span class="player-cash">${formatCash(p.cash)}</span>
                </div>
                <div class="player-dice-status">
                    <span class="dice-label">남은 주사위: ${p.diceRemaining}개</span>
                    <div class="dice-dots-bar">${dicePipsHtml}</div>
                </div>
            `;
            playersListEl.appendChild(li);
        });
    }

    // 6개 카지노 보드 렌더링
    function renderCasinos() {
        casinosGrid.innerHTML = '';

        game.casinos.forEach(casino => {
            const card = document.createElement('div');
            card.className = `casino-mat casino-${casino.number}`;
            card.dataset.number = casino.number;

            // 카지노 상금 지폐 스택
            const billsHtml = casino.bills.map((bill, idx) => `
                <div class="cash-bill bill-${bill / 10000}k" title="${idx + 1}등 상금: ${formatCash(bill)}">
                    <span class="bill-rank">${idx + 1}등</span>
                    <span class="bill-val">${formatCash(bill)}</span>
                </div>
            `).join('');

            // 플레이어별 주사위 배치 상태 분석 (동점 상쇄 여부 검출)
            const counts = {};
            const placedPlayers = [];
            game.players.forEach(p => {
                const count = casino.dice[p.id] || 0;
                if (count > 0) {
                    counts[count] = (counts[count] || 0) + 1;
                    placedPlayers.push({ player: p, count });
                }
            });

            // 주사위 시각화 & 동점 마킹
            let diceDisplayHtml = '';
            let hasTies = false;

            if (placedPlayers.length === 0) {
                diceDisplayHtml = `<div class="empty-casino-notice">배치된 주사위 없음</div>`;
            } else {
                // 주사위 많은 순서대로 표시
                placedPlayers.sort((a, b) => b.count - a.count);

                diceDisplayHtml = `<div class="placed-dice-rows">` + placedPlayers.map(item => {
                    const isTied = counts[item.count] > 1;
                    if (isTied) hasTies = true;

                    let diceIcons = '';
                    for (let d = 0; d < item.count; d++) {
                        diceIcons += createDiceSvg(casino.number, item.player.color, '#ffffff');
                    }

                    return `
                        <div class="placed-dice-group ${isTied ? 'is-tied' : ''}" title="${item.player.name}: ${item.count}개 ${isTied ? '(동점 탈락 위기!)' : ''}">
                            <div class="placed-owner" style="color: ${item.player.color}">${item.player.name} (${item.count}개)</div>
                            <div class="dice-icons-wrapper">${diceIcons}</div>
                            ${isTied ? '<span class="tie-badge">⚡ 동점 상쇄</span>' : ''}
                        </div>
                    `;
                }).join('') + `</div>`;
            }

            card.innerHTML = `
                <div class="casino-header">
                    <div class="casino-number-badge">
                        ${createDiceSvg(casino.number, '#f8fafc', '#0f172a')}
                        <span class="casino-title">${casino.number}번 카지노</span>
                    </div>
                    <div class="casino-total-cash" title="총 상금액">
                        <span class="cash-label">총 상금</span>
                        <span class="cash-sum">${formatCash(casino.totalCash)}</span>
                    </div>
                </div>
                <div class="casino-bills-rack">
                    ${billsHtml}
                </div>
                <div class="casino-dice-area">
                    ${diceDisplayHtml}
                </div>
            `;

            // 클릭으로 주사위 배치 가능 여부 시각 효과 (인간 턴일 때)
            const humanPlayer = game.getActivePlayer();
            if (humanPlayer.isHuman && game.state === 'WAITING_SELECT') {
                const canPlace = game.currentRoll.includes(casino.number);
                if (canPlace) {
                    card.classList.add('can-place-target');
                    card.addEventListener('click', () => {
                        game.selectDiceNumber(casino.number);
                    });
                }
            }

            casinosGrid.appendChild(card);
        });
    }

    // 굴려진 주사위 선택 영역 렌더링
    function renderDiceRolledArea() {
        const activePlayer = game.getActivePlayer();

        if (game.state === 'WAITING_ROLL') {
            diceSelectionArea.style.display = 'block';
            diceRolledContainer.innerHTML = '';
            if (activePlayer.isHuman) {
                rollButton.style.display = 'inline-flex';
                rollButton.disabled = false;
                rollButton.textContent = `🎲 주사위 ${activePlayer.diceRemaining}개 굴리기`;
            } else {
                rollButton.style.display = 'none';
                diceRolledContainer.innerHTML = `<div class="ai-rolling-msg">🤖 <strong>${activePlayer.name}</strong> 차례입니다. 주사위를 굴리고 전략을 분석하는 중...</div>`;
            }
        } else if (game.state === 'WAITING_SELECT') {
            rollButton.style.display = 'none';
            diceSelectionArea.style.display = 'block';

            if (activePlayer.isHuman) {
                // 숫자별 그룹화
                const counts = {};
                game.currentRoll.forEach(d => {
                    counts[d] = (counts[d] || 0) + 1;
                });

                let groupsHtml = `
                    <div class="select-instruction-text">
                        배치할 <strong>주사위 번호</strong>를 클릭하세요 (해당 번호의 주사위가 모두 지정된 카지노로 이동합니다):
                    </div>
                    <div class="dice-pick-groups">
                `;

                Object.keys(counts).forEach(numStr => {
                    const num = Number(numStr);
                    const count = counts[num];
                    let diceSvgs = '';
                    for (let i = 0; i < count; i++) {
                        diceSvgs += createDiceSvg(num, activePlayer.color, '#ffffff');
                    }

                    groupsHtml += `
                        <button class="dice-group-btn" data-number="${num}">
                            <div class="dice-row">${diceSvgs}</div>
                            <span class="group-btn-label">⚂ ${num}번 카지노로 <strong>${count}개</strong> 배치</span>
                        </button>
                    `;
                });

                groupsHtml += `</div>`;
                diceRolledContainer.innerHTML = groupsHtml;

                // 클릭 이벤트 연결
                diceRolledContainer.querySelectorAll('.dice-group-btn').forEach(btn => {
                    btn.addEventListener('click', () => {
                        const num = Number(btn.dataset.number);
                        game.selectDiceNumber(num);
                    });
                });
            } else {
                // AI 플레이어가 굴린 주사위 미리보기
                const diceSvgs = game.currentRoll.map(d => createDiceSvg(d, activePlayer.color, '#ffffff')).join('');
                diceRolledContainer.innerHTML = `
                    <div class="ai-rolling-msg">
                        🤖 <strong>${activePlayer.name}</strong> 굴림 결과:
                        <div class="dice-row-center">${diceSvgs}</div>
                    </div>
                `;
            }
        } else {
            diceSelectionArea.style.display = 'none';
        }
    }

    // 로그 렌더링
    function renderLog(entry) {
        const div = document.createElement('div');
        div.className = `log-entry ${entry.type || 'info'}`;
        div.innerHTML = `<span class="log-time">${entry.time}</span> <span class="log-msg">${entry.text}</span>`;
        gameLogList.insertBefore(div, gameLogList.firstChild);
    }

    // 상태 변화 통합 업데이트 리스너
    window.onStateChange = function(g) {
        roundNumberEl.textContent = `${g.currentRound} / ${g.totalRounds}`;
        const active = g.getActivePlayer();
        activePlayerNameEl.textContent = active.name;
        activePlayerBanner.style.borderColor = active.color;

        renderPlayers();
        renderCasinos();
        renderDiceRolledArea();
    };

    window.onGameLog = function(entry) {
        renderLog(entry);
    };

    // 주사위 굴릴 때 애니메이션 및 사운드
    window.onDiceRolled = function(rolls, player) {
        if (window.sound) window.sound.playDiceRoll();
    };

    // 라운드 정산 모달 렌더러
    window.onRoundSettled = function(results, onContinue) {
        let html = `
            <div class="settle-summary-header">
                <h3>라운드 ${game.currentRound} 카지노 최종 정산 결과</h3>
                <p>동일한 개수의 주사위를 올린 플레이어들은 <span class="highlight-tie">서로 상쇄되어 탈락</span>합니다!</p>
            </div>
            <div class="settle-casinos-list">
        `;

        results.forEach(res => {
            html += `
                <div class="settle-casino-card">
                    <div class="settle-card-title">
                        ${createDiceSvg(res.casinoNumber, '#f8fafc', '#0f172a')}
                        <strong>${res.casinoNumber}번 카지노</strong>
                        <span class="settle-payout-total">상금 ${res.totalBills.map(b => formatCash(b)).join(' + ')}</span>
                    </div>
            `;

            if (res.eliminated.length > 0) {
                html += `
                    <div class="settle-eliminated-box">
                        <span class="elim-title">⚡ 동점 탈락 (${res.eliminated[0].count}개씩 동점):</span>
                        ${res.eliminated.map(e => `<span class="elim-name" style="color: ${game.players[e.playerId].color}">${game.players[e.playerId].name}</span>`).join(', ')}
                    </div>
                `;
            }

            if (res.payouts.length > 0) {
                html += `<div class="settle-winners-list">`;
                res.payouts.forEach(p => {
                    html += `
                        <div class="settle-winner-item">
                            <span class="winner-rank">🥇 ${p.rank}등</span>
                            <span class="winner-name" style="color: ${p.player.color}"><strong>${p.player.name}</strong> (주사위 ${p.diceCount}개)</span>
                            <span class="winner-prize">+${formatCash(p.billWon)}</span>
                        </div>
                    `;
                });
                html += `</div>`;
            } else {
                html += `<div class="no-winner-note">수령자 없음 (주사위 없거나 전원 동점 탈락)</div>`;
            }

            if (res.unclaimedBills.length > 0) {
                html += `<div class="unclaimed-note">남은 지폐 카지노로 환수: ${res.unclaimedBills.map(b => formatCash(b)).join(', ')}</div>`;
            }

            html += `</div>`;
        });

        html += `</div>`;
        settlementContent.innerHTML = html;
        settlementModal.style.display = 'flex';

        // 다음 라운드 버튼 이벤트
        nextRoundBtn.onclick = () => {
            settlementModal.style.display = 'none';
            if (window.sound) window.sound.playClick();
            if (game.currentRound < game.totalRounds) {
                game.startRound(game.currentRound + 1);
            } else {
                onContinue();
            }
        };
    };

    // 게임 오버 모달
    window.onGameOver = function(finalRanking) {
        if (window.sound) window.sound.playFanfare();

        let podiumHtml = `
            <div class="ranking-table">
        `;

        finalRanking.forEach((p, idx) => {
            const medal = idx === 0 ? '🏆 1위 (우승!)' : (idx === 1 ? '🥈 2위' : (idx === 2 ? '🥉 3위' : '4위'));
            podiumHtml += `
                <div class="rank-row ${idx === 0 ? 'champion' : ''}">
                    <span class="rank-pos">${medal}</span>
                    <span class="rank-player" style="color: ${p.color}"><strong>${p.name}</strong></span>
                    <span class="rank-cash">${formatCash(p.cash)}</span>
                    <span class="rank-bills">(지폐 ${p.billsWon.length}장)</span>
                </div>
            `;
        });

        podiumHtml += `</div>`;
        podiumContainer.innerHTML = podiumHtml;
        gameOverModal.style.display = 'flex';
    };

    // 주사위 굴리기 버튼 클릭
    rollButton.addEventListener('click', () => {
        if (game.state === 'WAITING_ROLL' && game.getActivePlayer().isHuman) {
            game.rollActivePlayerDice();
        }
    });

    // 재시작 버튼
    restartBtn.addEventListener('click', () => {
        gameOverModal.style.display = 'none';
        if (window.sound) window.sound.playClick();
        game.startNewGame();
    });

    // 규칙 모달 핸들러
    rulesBtn.addEventListener('click', () => {
        rulesModal.style.display = 'flex';
        if (window.sound) window.sound.playClick();
    });
    closeRulesBtn.addEventListener('click', () => {
        rulesModal.style.display = 'none';
        if (window.sound) window.sound.playClick();
    });

    // 음소거 토글
    muteBtn.addEventListener('click', () => {
        const isMuted = window.sound.toggleMute();
        muteBtn.textContent = isMuted ? '🔇 음소거 중' : '🔊 사운드 ON';
        muteBtn.classList.toggle('muted', isMuted);
    });

    // 게임 속도 토글
    speedBtn.addEventListener('click', () => {
        window.gameSpeed = window.gameSpeed === 'normal' ? 'fast' : 'normal';
        speedBtn.textContent = window.gameSpeed === 'fast' ? '⚡ 고속 모드' : '⏱️ 보통 속도';
    });

    // 초기 게임 시작
    game.startNewGame();
});
