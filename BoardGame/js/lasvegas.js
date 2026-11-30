// Las Vegas Board Game Engine
// Official Rules based on Rüdiger Dorn's "Las Vegas"

class LasVegasGame {
    constructor() {
        this.totalRounds = 4;
        this.currentRound = 1;
        this.activePlayerIndex = 0;
        this.moneyDeck = [];
        this.discardDeck = [];
        this.isGameOver = false;
        this.state = 'INIT'; // INIT, WAITING_ROLL, WAITING_SELECT, SETTLING, ROUND_OVER, GAME_OVER

        // 4인 플레이어 설정
        this.players = [
            { id: 0, name: '플레이어 (나)', isHuman: true, color: '#ef4444', colorName: 'red', diceTotal: 8, diceRemaining: 8, cash: 0, billsWon: [] },
            { id: 1, name: 'AI 에이스', isHuman: false, color: '#3b82f6', colorName: 'blue', diceTotal: 8, diceRemaining: 8, cash: 0, billsWon: [], personality: 'aggressive' },
            { id: 2, name: 'AI 잭팟', isHuman: false, color: '#10b981', colorName: 'green', diceTotal: 8, diceRemaining: 8, cash: 0, billsWon: [], personality: 'greedy' },
            { id: 3, name: 'AI 럭키', isHuman: false, color: '#f59e0b', colorName: 'yellow', diceTotal: 8, diceRemaining: 8, cash: 0, billsWon: [], personality: 'tactical' }
        ];

        // 6개 카지노 (1~6번)
        this.casinos = [];
        for (let i = 1; i <= 6; i++) {
            this.casinos.push({
                number: i,
                bills: [],
                totalCash: 0,
                // 플레이어별 배치된 주사위 수: { 0: count, 1: count, ... }
                dice: { 0: 0, 1: 0, 2: 0, 3: 0 }
            });
        }

        // 현재 턴 굴린 주사위 목록
        this.currentRoll = [];
        this.logs = [];
    }

    log(msg, type = 'info') {
        const entry = { text: msg, type, time: new Date().toLocaleTimeString('ko-KR') };
        this.logs.unshift(entry);
        if (window.onGameLog) window.onGameLog(entry);
    }

    // 54장 공식 지폐 덱 구성
    createMoneyDeck() {
        const deck = [];
        const config = [
            { val: 10000, count: 5 },
            { val: 20000, count: 8 },
            { val: 30000, count: 8 },
            { val: 40000, count: 8 },
            { val: 50000, count: 8 },
            { val: 60000, count: 5 },
            { val: 70000, count: 5 },
            { val: 80000, count: 5 },
            { val: 90000, count: 5 }
        ];
        config.forEach(c => {
            for (let i = 0; i < c.count; i++) deck.push(c.val);
        });
        // 셔플
        for (let i = deck.length - 1; i > 0; i--) {
            const j = Math.floor(Math.random() * (i + 1));
            [deck[i], deck[j]] = [deck[j], deck[i]];
        }
        return deck;
    }

    startNewGame() {
        this.currentRound = 1;
        this.isGameOver = false;
        this.moneyDeck = this.createMoneyDeck();
        this.discardDeck = [];
        this.logs = [];

        this.players.forEach(p => {
            p.cash = 0;
            p.billsWon = [];
            p.diceRemaining = p.diceTotal;
        });

        this.log("🎲 새 라스베가스 게임이 시작되었습니다! (총 4라운드)", "highlight");
        this.startRound(1);
    }

    startRound(roundNum) {
        this.currentRound = roundNum;
        this.log(`===== 라운드 ${roundNum} 시작 =====`, "round");

        // 주사위 초기화
        this.players.forEach(p => {
            p.diceRemaining = p.diceTotal;
        });

        // 6개 카지노에 지폐 분배: 각 카지노마다 최소 $50,000이 될 때까지 지폐 뽑기
        this.casinos.forEach(c => {
            c.bills = [];
            c.totalCash = 0;
            c.dice = { 0: 0, 1: 0, 2: 0, 3: 0 };

            while (c.totalCash < 50000) {
                if (this.moneyDeck.length === 0) {
                    this.moneyDeck = this.createMoneyDeck(); // 덱 소진 시 리필
                }
                const bill = this.moneyDeck.pop();
                c.bills.push(bill);
                c.totalCash += bill;
            }
            // 큰 금액부터 내림차순 정렬 (1등이 가장 큰 지폐를 가져감)
            c.bills.sort((a, b) => b - a);
        });

        // 선 플레이어: 1라운드는 0번(인간), 2라운드는 1번, 3라운드는 2번, 4라운드는 3번
        this.activePlayerIndex = (roundNum - 1) % this.players.length;
        this.log(`이번 라운드의 선 플레이어는 '${this.getActivePlayer().name}'입니다.`);
        
        this.state = 'WAITING_ROLL';
        if (window.onStateChange) window.onStateChange(this);

        // 첫 플레이어가 AI면 자동으로 턴 진행
        if (!this.getActivePlayer().isHuman) {
            setTimeout(() => this.processAITurn(), 600);
        }
    }

    getActivePlayer() {
        return this.players[this.activePlayerIndex];
    }

    // 주사위 굴리기
    rollActivePlayerDice() {
        const player = this.getActivePlayer();
        if (player.diceRemaining <= 0) return null;

        const rolls = [];
        for (let i = 0; i < player.diceRemaining; i++) {
            rolls.push(Math.floor(Math.random() * 6) + 1);
        }
        rolls.sort((a, b) => a - b);
        this.currentRoll = rolls;
        this.state = 'WAITING_SELECT';

        this.log(`[${player.name}] 주사위 ${rolls.length}개를 굴렸습니다: [${rolls.join(', ')}]`);
        if (window.onDiceRolled) window.onDiceRolled(rolls, player);
        if (window.onStateChange) window.onStateChange(this);

        return rolls;
    }

    // 주사위 눈금 번호 선택하여 카지노에 배치
    selectDiceNumber(number) {
        if (this.state !== 'WAITING_SELECT') return false;
        const player = this.getActivePlayer();

        // 선택한 숫자의 주사위 개수 세기
        const matchingDice = this.currentRoll.filter(d => d === number);
        if (matchingDice.length === 0) return false;

        const count = matchingDice.length;
        const casino = this.casinos[number - 1];

        // 카지노에 주사위 배치
        casino.dice[player.id] = (casino.dice[player.id] || 0) + count;
        player.diceRemaining -= count;

        this.log(`[${player.name}] ⚂ ${number}번 카지노에 주사위 ${count}개를 배치했습니다. (남은 주사위: ${player.diceRemaining}개)`);

        this.currentRoll = [];
        this.state = 'WAITING_ROLL';

        // 사운드 재생
        if (window.sound) window.sound.playDicePlace();

        // 턴 종료 처리 및 다음 플레이어로 이동
        this.nextTurn();
        return true;
    }

    // 다음 차례 플레이어 결정
    nextTurn() {
        // 모든 플레이어가 주사위를 소진했는지 검사
        const totalRemaining = this.players.reduce((sum, p) => sum + p.diceRemaining, 0);
        if (totalRemaining === 0) {
            this.state = 'SETTLING';
            if (window.onStateChange) window.onStateChange(this);
            setTimeout(() => this.settleRound(), 800);
            return;
        }

        // 주사위가 남아있는 다음 플레이어 탐색
        let nextIndex = (this.activePlayerIndex + 1) % this.players.length;
        while (this.players[nextIndex].diceRemaining === 0) {
            nextIndex = (nextIndex + 1) % this.players.length;
        }
        this.activePlayerIndex = nextIndex;

        const nextPlayer = this.getActivePlayer();
        if (window.onStateChange) window.onStateChange(this);

        if (!nextPlayer.isHuman) {
            setTimeout(() => this.processAITurn(), 700);
        }
    }

    // AI 턴 자동 처리
    processAITurn() {
        const player = this.getActivePlayer();
        if (player.isHuman || player.diceRemaining === 0 || this.state === 'SETTLING') return;

        // 1. 주사위 굴리기
        const rolls = this.rollActivePlayerDice();
        if (window.sound) window.sound.playDiceRoll();

        // 2. 전략적 선택 딜레이 후 선택
        const delay = window.gameSpeed === 'fast' ? 400 : 900;
        setTimeout(() => {
            const chosenNumber = window.aiEngine.chooseBestNumber(this, player, rolls);
            this.selectDiceNumber(chosenNumber);
        }, delay);
    }

    // 라운드 정산 (동점 상쇄 및 지폐 분배)
    settleRound() {
        this.log(`✨ 라운드 ${this.currentRound} 주사위 배치가 모두 끝났습니다! 카지노 정산을 시작합니다.`, "highlight");
        if (window.sound) window.sound.playFanfare();

        const roundResults = [];

        // 1~6번 카지노 순차 정산
        for (let i = 0; i < 6; i++) {
            const casino = this.casinos[i];
            const diceCounts = [];

            // 각 플레이어별 배치 주사위
            for (let pid = 0; pid < this.players.length; pid++) {
                const count = casino.dice[pid] || 0;
                if (count > 0) {
                    diceCounts.push({ playerId: pid, count });
                }
            }

            // 동점 상쇄 규칙 (중복된 주사위 수를 가진 플레이어 탈락)
            const countFrequency = {};
            diceCounts.forEach(dc => {
                countFrequency[dc.count] = (countFrequency[dc.count] || 0) + 1;
            });

            const eliminated = [];
            const survivors = [];

            diceCounts.forEach(dc => {
                if (countFrequency[dc.count] > 1) {
                    eliminated.push(dc);
                } else {
                    survivors.push(dc);
                }
            });

            // 살아남은 플레이어들을 주사위 개수 내림차순 정렬
            survivors.sort((a, b) => b.count - a.count);

            // 상금 분배
            const payouts = [];
            const billsCopy = [...casino.bills]; // 큰 금액 순서대로 정렬되어 있음

            survivors.forEach((survivor, rank) => {
                if (billsCopy.length > 0) {
                    const billWon = billsCopy.shift();
                    const player = this.players[survivor.playerId];
                    player.cash += billWon;
                    player.billsWon.push(billWon);
                    payouts.push({
                        player,
                        billWon,
                        rank: rank + 1,
                        diceCount: survivor.count
                    });
                }
            });

            roundResults.push({
                casinoNumber: casino.number,
                totalBills: casino.bills,
                survivors,
                eliminated,
                payouts,
                unclaimedBills: billsCopy
            });
        }

        if (window.onRoundSettled) {
            window.onRoundSettled(roundResults, () => {
                this.finishRoundSettlement();
            });
        } else {
            this.finishRoundSettlement();
        }
    }

    finishRoundSettlement() {
        if (this.currentRound >= this.totalRounds) {
            this.state = 'GAME_OVER';
            this.isGameOver = true;
            this.log(`🏆 게임 종료! 최종 4라운드가 모두 완료되었습니다.`, "highlight");
            if (window.onGameOver) window.onGameOver(this.getFinalRanking());
        } else {
            this.state = 'ROUND_OVER';
            this.log(`라운드 ${this.currentRound} 정산 완료. 다음 라운드로 이동합니다.`);
            if (window.onRoundOver) window.onRoundOver(this.currentRound);
        }
        if (window.onStateChange) window.onStateChange(this);
    }

    getFinalRanking() {
        const sorted = [...this.players].sort((a, b) => {
            if (b.cash !== a.cash) return b.cash - a.cash;
            // 상금 동점 시 보유 지폐 장수가 많은 사람이 승리
            return b.billsWon.length - a.billsWon.length;
        });
        return sorted;
    }
}

window.LasVegasGame = LasVegasGame;
